"""Tests for time semantics, leakage, full replay, and persisted first issues."""

import json
from argparse import Namespace
from pathlib import Path
from zipfile import ZipFile

import numpy as np
import pandas as pd
import pytest
import yaml

from app.archive import load_package, summary
from energy import __main__ as cli
from energy import data
from energy.data import DAY, Q, calendar_day, design, normalize, settings
from energy.model import backtest, fit, folds, forecast, predict
from energy.report import by_day, forecast_summary

DEFAULT = Path("configs/default.yaml")
TZ = "Asia/Seoul"


def raw_days(start, days):
    t = pd.date_range(start, periods=days * 96, freq="15min")
    return pd.DataFrame(
        {
            "date": t.strftime("%d/%m/%Y ") + (t + Q).strftime("%H:%M"),
            "Usage_kWh": np.arange(len(t)) % 96,
        }
    )


def test_year_end():
    raw = raw_days("2018-12-30", 2)
    df = normalize(raw, "2018-12-30", 2)
    assert str(df.end_at.iloc[-1]) == "2019-01-01 00:00:00+09:00"
    assert df.start_at.iloc[-1].strftime("%m-%d %H:%M") == "12-31 23:45"
    assert df.raw_line.iloc[-1] == 193 and df.raw_date.iloc[-1] == "31/12/2018 00:00"
    assert df.actual_kwh.sum() == raw.Usage_kWh.sum()
    assert df.start_at.diff().dropna().eq(Q).all()


@pytest.mark.parametrize(
    "idx,col,bad",
    [
        (0, "Usage_kWh", np.nan),
        (0, "Usage_kWh", -1),
        (2, "date", "01/01/2018 00:15"),
        (94, "date", "01/01/2018 23:30"),
        (95, "date", "02/01/2018 00:00"),
    ],
)
def test_bad_input(idx, col, bad):
    raw = raw_days("2018-01-01", 1)
    if col == "Usage_kWh":
        raw[col] = raw[col].astype(float)
    raw.loc[idx, col] = bad
    with pytest.raises(ValueError, match="line"):
        normalize(raw, "2018-01-01", 1)


def test_training_boundaries():
    cfg = settings(DEFAULT)
    periods = list(folds(cfg))
    assert sum((e - s).days + 1 for _, s, e in periods) == 122
    assert [e.strftime("%m-%d") for e, _, _ in periods] == ["06-29", "07-30", "08-30", "09-29"]
    assert periods[-1][-1] == calendar_day("2018-10-30", cfg)
    for train_end, start, _ in periods:
        assert train_end + 2 * DAY == start


def test_only_past_measurements_are_features():
    cfg = settings(DEFAULT)
    t = calendar_day("2018-11-01", cfg)
    idx = pd.date_range(t - 7 * DAY, periods=8 * 96, tz=TZ, freq=Q)
    usage = pd.Series(np.arange(len(idx)), index=idx)
    x, s = design(usage, t, t, cfg)
    cutoff = t - pd.Timedelta(hours=8, minutes=15)
    assert s.cutoff_at.eq(cutoff).all() and s.issued_at.eq(cutoff + Q).all()
    assert s.end_at.iloc[-1] == t + DAY
    np.testing.assert_array_equal(x.lag_672, np.arange(96))
    assert x.mean_4.eq(usage[usage.index < cutoff].tail(4).mean()).all()
    assert not {"actual_kwh", "Load_Type", "Usage_kWh", "CO2(tCO2)"}.intersection(x)
    pd.testing.assert_frame_equal(x, design(usage[usage.index < cutoff], t, t, cfg)[0])
    with pytest.raises(ValueError, match="Incomplete"):
        design(usage.drop(cutoff - Q), t, t, cfg)
    with pytest.raises(ValueError, match="available"):
        design(usage, t, t, {**cfg, "delay_minutes": 3000})


def test_same_hour_peak_strict_threshold_and_tie():
    frame = pd.DataFrame({"forecast_kwh": [2.0] * 96, "interval": range(96)})
    s = summary(frame, 2)
    assert (s.total_kwh, s.peak_kwh, s.above, s.peak_hours) == (192, 8, (), tuple(range(24)))
    p = np.full(96, 2.0)
    p[4] = 3.0
    times = pd.Series(pd.date_range("2018-11-01", periods=96, freq=Q))
    detail = forecast_summary(frame.assign(start_at=times, baseline_kwh=2.0), 2).iloc[0]
    assert detail.forecast_kwh == 192 and detail.peak_kwh == 8 and detail.above_count == 0
    assert len(detail.peak_hours.split()) == 24 and detail.h23_kwh == 8
    scores = by_day(times, p, np.full(96, 2.0), 2).iloc[0]
    assert scores.peak_hit and scores.false_alarms == 1 and scores.missed == 0
    assert by_day(times, np.full(96, 2.0), p, 2).missed.iloc[0] == 1
    with pytest.raises(ValueError):
        summary(frame.iloc[:-1], 2)


def test_clip_and_preserve(tmp_path):
    class Regressor:
        def predict(self, x):
            return np.array([-1, 2, 0])

    result, n = predict(Regressor(), None)
    assert list(result) == [0, 2, 0] and n == 1
    p = tmp_path / "issue.csv"
    cli.keep_first(p, b"old")
    cli.keep_first(p, b"old")
    with pytest.raises(ValueError, match="Conflicting"):
        cli.keep_first(p, b"new")
    assert p.read_bytes() == b"old"


def test_offline_cli_flow(tmp_path, monkeypatch):
    # End-to-end offline replay. Only the fixture's raw CSV fingerprint is substituted.
    raw = raw_days("2018-01-01", 365)
    payload = raw.to_csv(index=False).encode()
    source = tmp_path / "fixture.zip"
    with ZipFile(source, "w") as z:
        z.writestr("Steel_industry_data.csv", payload)
    for mod in (data, cli):
        monkeypatch.setattr(mod, "CSV_SHA", data.digest(payload))
    config = yaml.safe_load(DEFAULT.read_text())
    config.update(
        validation_months=["2018-01-15"],
        test_start="2018-01-22",
        test_end="2018-01-24",
        boosting=[{"max_iter": 2}],
    )
    path = tmp_path / "settings.yaml"
    path.write_text(yaml.safe_dump(config))
    args = Namespace(stage="run", day=None, config=path, archive=source, output=tmp_path)
    cli.run(args)
    archive = load_package(tmp_path / "demo")
    assert all(len(d.intervals) == 96 and not d.error for d in archive.days.values())
    assert len(archive.days) == 3 and archive.manifest["method"] == "weekly"
    metrics = pd.read_csv(tmp_path / "reports" / "metrics.csv")
    assert metrics.slot_mae_kwh.max() == 0
    assert (tmp_path / "reports" / "diagnostics.png").is_file()
    args.stage = "forecast"
    args.day = "2018-01-22"
    cli.run(args)
    args.day = "2018-01-21"
    with pytest.raises(ValueError, match="origin"):
        cli.run(args)
    (tmp_path / "work" / "model.joblib").write_bytes(b"bad")
    with pytest.raises(ValueError, match="checksum"):
        cli.run(args)


def test_changing_future_cannot_affect_selection_or_first_day():
    cfg = settings(DEFAULT)
    t = calendar_day("2018-11-01", cfg)
    dates = pd.date_range("2018-01-01", periods=365 * 96, freq=Q, tz=TZ)
    s = pd.Series(
        (dates.hour > 8) * 50 + np.random.default_rng(22).uniform(size=len(dates)), index=dates
    )
    cfg.update(boosting=[{"max_iter": 3}])
    audit_future(s, cfg, t)


def audit_future(s, cfg, t, altered=None):
    base_cut = t - pd.Timedelta(hours=8, minutes=15)
    if altered is None:
        altered = s.copy()
        altered.loc[altered.index >= base_cut] = 1e6
    choices = []
    for series in [s, altered]:
        periods, rank = backtest(series, cfg)
        model = fit(series, cfg, rank.method.iloc[0])
        pred, _ = forecast(series, cfg, model, t, t)
        choices.append((periods, model.method, model.threshold, pred))
    assert choices[0][1:3] == choices[1][1:3]
    pd.testing.assert_frame_equal(choices[0][0], choices[1][0])
    pd.testing.assert_frame_equal(choices[0][-1], choices[1][-1])


@pytest.mark.skipif(
    not Path("work/intervals.csv").exists(), reason="Run energy prepare for full UCI audit"
)
def test_actual_uci_cutoff_and_daily_replay():
    cfg = settings(DEFAULT)
    s = data.load_usage(Path("work"), cfg)
    first = calendar_day("2018-11-01", cfg)
    # Reconstruct the adversarial copy from the preserved raw labels before fitting.
    raw = pd.read_csv("work/intervals.csv")
    raw = raw.rename(columns={"raw_date": "date", "actual_kwh": "Usage_kWh"})
    raw.loc[raw.index >= 303 * 96 + 63, "Usage_kWh"] = 1e6
    altered = normalize(raw, "2018-01-01", 365).set_index("start_at").actual_kwh
    assert altered.index[altered.eq(1e6)][0] == first - pd.Timedelta(hours=8, minutes=15)
    audit_future(s, cfg, first, altered)
    meta = json.loads(Path("demo/manifest.json").read_text())
    frozen = fit(s, cfg, meta["method"])
    expected = pd.read_csv("demo/forecasts.csv")
    for i in range(61):
        t = first + i * DAY
        observed = s[s.index < t - pd.Timedelta(hours=8, minutes=15)]
        pred, _ = forecast(observed, cfg, frozen, t, t)
        np.testing.assert_array_equal(
            pred.baseline_kwh, s.reindex(pred.start_at - 7 * DAY).to_numpy()
        )
        np.testing.assert_allclose(
            pred.forecast_kwh, expected.forecast_kwh.iloc[i * 96 : (i + 1) * 96], rtol=0, atol=1e-6
        )
