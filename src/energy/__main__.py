"""Run individual stages or the entire reproducible historical replay."""

import argparse
import json
from pathlib import Path
from zipfile import BadZipFile

import joblib
import numpy as np
import pandas as pd

from . import __version__
from .data import (
    CSV_SHA,
    DAY,
    SOURCE,
    Q,
    calendar_day,
    digest,
    load_usage,
    prepare,
    save_json,
    settings,
)
from .model import backtest, fit, forecast, labels
from .report import evaluate, forecast_summary

STAGES = ["prepare", "backtest", "train", "forecast", "evaluate", "export-demo"]


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def csv(frame):
    return frame.to_csv(
        index=False, lineterminator="\n", date_format="%Y-%m-%dT%H:%M:%S+09:00"
    ).encode()


def keep_first(path, payload):
    """Conflict on divergent predictions for a previously issued day."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != payload:
            raise ValueError(f"Conflicting first issue {path}. Use a new model version.")
        return
    with path.open("xb") as f:
        f.write(payload)


def bundle(work, cfg):
    meta = read(work / "model.json")
    if (
        meta["config_version"] != cfg["version"]
        or meta["data_version"] != CSV_SHA
        or meta["pipeline"] != __version__
    ):
        raise ValueError("Stale model. Run backtest and train.")
    return meta


def collect(work, usage, cfg, meta):
    """Read immutable first issues; join observations for scoring only."""
    base = work / "issues" / meta["model_version"]
    days = pd.date_range(cfg["test_start"], cfg["test_end"], tz=cfg["timezone"])
    pieces = []
    for day in days:
        path = base / f"{day.date()}.csv"
        if digest(path.read_bytes()) != read(path.with_suffix(".json"))["sha256"]:
            raise ValueError(f"Changed first issue at {path}")
        pieces.append(pd.read_csv(path))
    f = pd.concat(pieces, ignore_index=True)
    for col in ["issued_at", "cutoff_at", "start_at", "end_at"]:
        f[col] = pd.to_datetime(f[col], utc=True).dt.tz_convert(cfg["timezone"])
    index = pd.date_range(days[0], periods=len(days) * 96, freq=Q)
    issue = index.normalize() - DAY + pd.Timedelta(cfg["issue"] + ":00")
    if (
        len(f) != len(index)
        or not f.start_at.eq(index).all()
        or not f.end_at.eq(index + Q).all()
        or not f.model_version.eq(meta["model_version"]).all()
        or not f.issued_at.eq(issue).all()
        or not f.cutoff_at.eq(issue - pd.Timedelta(minutes=cfg["delay_minutes"])).all()
    ):
        raise ValueError("Incomplete or incompatible issue archive")
    values = f[["forecast_kwh", "baseline_kwh"]].to_numpy()
    if not np.isfinite(values).all() or (values < 0).any():
        raise ValueError("Invalid forecast values")
    f["actual_kwh"] = labels(usage, index)
    return f


def run(args):
    cfg = settings(args.config)
    archive = args.archive or Path(cfg["archive"])
    root = args.output
    reports = root / "reports"
    work = root / "work"
    reports.mkdir(exist_ok=True, parents=True)
    for stage in STAGES if args.stage == "run" else [args.stage]:
        print(
            f"[{stage}] config={cfg['version']} input={archive if stage == 'prepare' else work} output={root}",
            flush=True,
        )
        if stage == "prepare":
            print(prepare(archive, work, reports, cfg))
            continue
        usage = load_usage(work, cfg)
        if stage == "backtest":
            folds, ranking = backtest(usage, cfg)
            folds.to_csv(reports / "validation.csv", index=False, float_format="%.8f")
            ranking.to_csv(reports / "ranking.csv", index=False, float_format="%.8f")
            save_json(
                work / "choice.json",
                {
                    "method": ranking.method[0],
                    "config": cfg["version"],
                    "data": CSV_SHA,
                    "pipeline": __version__,
                },
            )
            print(ranking.to_string(index=False))
        elif stage == "train":
            choice = read(work / "choice.json")
            if (choice["config"], choice["data"], choice["pipeline"]) != (
                cfg["version"],
                CSV_SHA,
                __version__,
            ):
                raise ValueError("Selection mismatch. Repeat backtest.")
            frozen = fit(usage, cfg, choice["method"])
            joblib.dump(frozen, work / "model.joblib", compress=3)
            save_json(
                work / "model.json",
                {
                    "schema_version": 1,
                    "pipeline": __version__,
                    "source": SOURCE,
                    "data_version": CSV_SHA,
                    "config_version": cfg["version"],
                    "model_version": frozen.version,
                    "timezone": cfg["timezone"],
                    "start_date": cfg["test_start"],
                    "end_date": cfg["test_end"],
                    "training_end": str((frozen.first_day - 2 * DAY).date()),
                    "method": frozen.method,
                    "features": frozen.features,
                    "threshold_kwh": frozen.threshold,
                    "model_sha256": digest((work / "model.joblib").read_bytes()),
                },
            )
            print(frozen.version, "example threshold", frozen.threshold)
        elif stage == "forecast":
            meta = bundle(work, cfg)
            if digest((work / "model.joblib").read_bytes()) != meta["model_sha256"]:
                raise ValueError("Model checksum mismatch. Repeat train.")
            # Only deserialize a trusted local training output, never a demo asset.
            frozen = joblib.load(work / "model.joblib")
            first = calendar_day(args.day or cfg["test_start"], cfg)
            last = calendar_day(args.day or cfg["test_end"], cfg)
            if last > calendar_day(cfg["test_end"], cfg):
                raise ValueError("Choose a date within the test period")
            pred, clipped = forecast(usage, cfg, frozen, first, last)
            for day, g in pred.groupby(pred.start_at.dt.date):
                path = work / "issues" / frozen.version / f"{day}.csv"
                payload = csv(g)
                keep_first(path, payload)
                keep_first(
                    path.with_suffix(".json"), json.dumps({"sha256": digest(payload)}).encode()
                )
            plan = forecast_summary(pred, frozen.threshold)
            if args.day:
                dest = reports / f"day_ahead_{first.date()}.csv"
                print(
                    plan[["date", "forecast_kwh", "peak_hours", "above_count"]].to_string(
                        index=False
                    )
                )
            else:
                dest = reports / "day_ahead.csv"
                save_json(
                    reports / "forecast_counts.json", {"intervals": len(pred), "clipped": clipped}
                )
            plan.to_csv(dest, index=False, float_format="%.6f")
            print("Clock hours and threshold intervals:", dest)
            print(f"{len(pred)} intervals, {clipped} clipped, {path.parent}")
        else:
            meta = bundle(work, cfg)
            aligned = collect(work, usage, cfg, meta)
            if stage == "evaluate":
                print(evaluate(aligned, meta["threshold_kwh"], reports).to_string(index=False))
            else:
                demo = root / "demo"
                demo.mkdir(parents=True, exist_ok=True)
                meta.pop("model_sha256")
                meta["attribution"] = (
                    "V E, S., Shin, C., & Cho, Y. (2021). Steel Industry Energy Consumption. UCI. CC BY 4.0. https://doi.org/10.24432/C52G8C"
                )
                for name, data in [
                    ("forecasts", aligned.drop(columns="actual_kwh")),
                    ("actuals", aligned[["start_at", "actual_kwh"]]),
                ]:
                    payload = csv(data)
                    dest = demo / (name + ".csv")
                    if (
                        name == "forecasts"
                        and (demo / "manifest.json").exists()
                        and read(demo / "manifest.json")["model_version"] == meta["model_version"]
                    ):
                        keep_first(dest, payload)
                    else:
                        dest.write_bytes(payload)
                    meta[name + "_sha256"] = digest(payload)
                save_json(demo / "manifest.json", meta)
                print(demo, len(aligned), "rows")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=[*STAGES, "run"])
    parser.add_argument("--config", type=Path, default=Path("configs/default.yaml"))
    parser.add_argument(
        "--archive", type=Path, help="Override the archive path in the configuration"
    )
    parser.add_argument("--output", type=Path, default=Path("."))
    parser.add_argument("--day", help="Single target date (forecast stage only)")
    args = parser.parse_args()
    if args.day and args.stage != "forecast":
        parser.error("--day is available for forecast only")
    try:
        run(args)
    except (ValueError, KeyError, OSError, BadZipFile) as exc:
        parser.exit(2, f"energy: {exc}\n")


if __name__ == "__main__":
    main()
