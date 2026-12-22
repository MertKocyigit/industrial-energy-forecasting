"""Held-out metrics use untouched, unrounded observations and exported predictions."""

import numpy as np
import pandas as pd


def forecast_summary(frame, threshold):
    """Summarize the issue before any observations are joined."""
    records = []
    for date, day in frame.groupby(frame.start_at.dt.date):
        values = day.forecast_kwh.to_numpy()
        if len(values) != 96 or not np.isfinite(values).all():
            raise ValueError(f"Incomplete issue on {date}")
        hourly = values.reshape(24, 4).sum(axis=1).round(6)
        peaks = np.flatnonzero(hourly == hourly.max())
        high = day.loc[values > threshold, "start_at"].dt.strftime("%H:%M")
        records.append(
            {
                "date": date,
                "forecast_kwh": values.sum(),
                "baseline_kwh": day.baseline_kwh.sum(),
                "peak_hours": " ".join(f"{h:02}:00" for h in peaks),
                "peak_kwh": hourly.max(),
                "threshold_kwh": threshold,
                "above_count": len(high),
                "above_starts_kst": " ".join(high),
                **{f"h{h:02}_kwh": v for h, v in enumerate(hourly)},
            }
        )
    return pd.DataFrame(records)


def by_day(times, pred, actual, threshold):
    p, a = (np.asarray(v).reshape(-1, 96) for v in (pred, actual))

    def hourly(arr):
        return arr.reshape(-1, 24, 4).sum(axis=2).round(6)

    ph, ah = hourly(p), hourly(a)
    peak = ph.argmax(axis=1)
    return pd.DataFrame(
        {
            "date": times.dt.date.iloc[::96].to_numpy(),
            "forecast_kwh": p.sum(axis=1),
            "actual_kwh": a.sum(axis=1),
            "total_abs_error_kwh": np.abs(p.sum(axis=1) - a.sum(axis=1)),
            "slot_mae_kwh": np.abs(p - a).mean(axis=1),
            "peak_hour": peak,
            "actual_peak_hour": ah.argmax(axis=1),
            "peak_hit": ah[np.arange(len(a)), peak] == ah.max(axis=1),
            "missed": ((p <= threshold) & (a > threshold)).sum(axis=1),
            "false_alarms": ((p > threshold) & (a <= threshold)).sum(axis=1),
            "observed_above": (a > threshold).sum(axis=1),
        }
    )


def evaluate(frame, threshold, reports):
    reports.mkdir(parents=True, exist_ok=True)
    dates = frame.start_at
    actual = frame.actual_kwh
    summaries = []
    all_days = []
    hours = []
    for name, col in [("weekly", "baseline_kwh"), ("selected", "forecast_kwh")]:
        daily = by_day(dates, frame[col], actual, threshold).assign(method=name)
        all_days.append(daily)
        error = (frame[col] - actual).abs()
        hours.append(error.groupby(dates.dt.hour).mean().rename(name))
        days = pd.to_datetime(daily.date)
        for period, part in [
            ("all", daily),
            ("weekday", daily[days.dt.day_of_week < 5]),
            ("weekend", daily[days.dt.day_of_week >= 5]),
            *daily.groupby(days.dt.strftime("%Y-%m")),
        ]:
            if part.empty:
                continue
            summaries.append(
                {
                    "method": name,
                    "period": period,
                    "days": len(part),
                    "slot_mae_kwh": part.slot_mae_kwh.mean(),
                    "daily_mae_kwh": part.total_abs_error_kwh.mean(),
                    "peak_hit_rate": part.peak_hit.mean(),
                    "threshold_kwh": threshold,
                    "observed_above": part.observed_above.sum(),
                    "missed": part.missed.sum(),
                    "false_alarms": part.false_alarms.sum(),
                }
            )
    metrics = pd.DataFrame(summaries)
    hourly = pd.concat(hours, axis=1).rename_axis("hour_kst").reset_index()
    worst = daily.nlargest(3, "total_abs_error_kwh")
    for table, path in (
        (metrics, "metrics"),
        (pd.concat(all_days), "daily"),
        (hourly, "hourly_mae"),
        (worst, "worst_days"),
    ):
        table.to_csv(reports / f"{path}.csv", index=False, float_format="%.6f")
    plot(frame, hourly, worst.iloc[0].date, reports)
    return metrics


def plot(frame, hourly, worst, reports):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(1, 3, figsize=(14.6, 4.3), gridspec_kw={"width_ratios": [1.25, 1.25, 1]})
    fig.subplots_adjust(left=0.05, right=0.983, bottom=0.21, top=0.74, wspace=0.24)
    fig.text(
        0.05,
        0.886,
        "Steel plant   /   Day-ahead performance",
        fontsize=17,
        weight="bold",
        color="#102d3e",
    )
    for a, date, heading in zip(
        ax[:2], [frame.start_at.iloc[0].date(), worst], ["First test day", "Largest daily miss"]
    ):
        d = frame[frame.start_at.dt.date == date]
        t = np.arange(96) / 4
        a.step(t, d.actual_kwh, where="post", color="#102d3e", label="Observed", lw=1.8)
        a.plot(t, d.baseline_kwh, "--", color="#a05218", label="Last week", alpha=0.8, lw=1.2)
        a.plot(t, d.forecast_kwh, color="#008373", lw=2, label="Forecast")
        a.set_title(f"{heading}  ·  {date:%d %b}", loc="left", fontsize=11)
        a.set_ylim(bottom=0)
    a = ax[-1]
    a.plot(hourly.hour_kst, hourly.weekly, "--", color="#a05218")
    a.plot(hourly.hour_kst, hourly.selected, color="#008373", lw=2)
    a.set_title("Mean absolute error by hour", loc="left", fontsize=11)
    for a in ax:
        a.set(xlim=(0, 24), xticks=np.arange(0, 25, 6), ylabel="kWh / 15 min")
        a.set_ylim(bottom=0)
        a.spines[:].set_visible(False)
        a.grid(axis="y", color="#dfe7eb")
        a.tick_params(length=0, pad=6)
    fig.legend(
        *ax[0].get_legend_handles_labels(),
        loc="lower left",
        ncol=3,
        frameon=False,
        bbox_to_anchor=(0.04, 0.018),
    )
    fig.text(0.95, 0.055, "Local hour (KST)   /   November–December 2018", ha="right", fontsize=10)
    fig.savefig(reports / "diagnostics.png", dpi=140)
    plt.close(fig)
