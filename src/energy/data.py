"""Validate raw order and expose time-indexed, interval-start consumption."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

import numpy as np
import pandas as pd
import yaml

SOURCE = "https://archive.ics.uci.edu/dataset/851/steel+industry+energy+consumption"
URL = "https://archive.ics.uci.edu/static/public/851/steel+industry+energy+consumption.zip"
CSV_SHA = "9b1cee6f9cb9cd9df2b95814ca90a9a2ff15b7f5f1fba0fae3c643e82072eacc"
Q = pd.Timedelta(minutes=15)
DAY = pd.Timedelta(days=1)


def digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def save_json(path, payload):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(
        json.dumps(payload, indent=2, allow_nan=False, sort_keys=True) + "\n", encoding="utf8"
    )


def settings(path: Path) -> dict:
    cfg = yaml.safe_load(path.read_text(encoding="utf8"))
    hh, mm = map(int, cfg["issue"].split(":"))
    delay = cfg["delay_minutes"]
    if (cfg["timezone"], hh, mm, delay) != ("Asia/Seoul", 16, 0, 15):
        raise ValueError("This archive requires Asia/Seoul, 16:00 issue and 15 min delay")
    if not ("2018-01-01" <= cfg["test_start"] <= cfg["test_end"] <= "2018-12-31"):
        raise ValueError("Test range must be ordered and inside the 2018 archive")
    if not 0 < cfg["alert_quantile"] < 1:
        raise ValueError("alert_quantile must be strictly between zero and one")
    # Moving the local archive does not change the model or the data fingerprint.
    params = {k: v for k, v in cfg.items() if k != "archive"}
    cfg["version"] = digest(json.dumps(params, sort_keys=True).encode())[:12]
    return cfg


def normalize(raw: pd.DataFrame, start, days: int, timezone="Asia/Seoul"):
    """The raw date is the operating day, including its terminal midnight."""
    if not {"date", "Usage_kWh"} <= set(raw):
        raise ValueError("Missing date or Usage_kWh")
    if len(raw) != 96 * days:
        raise ValueError(f"Expected {days * 96} rows, found {len(raw)}")
    raw = raw.reset_index(drop=True)
    t = pd.to_datetime(raw.date, format="%d/%m/%Y %H:%M", errors="coerce")
    midnight = t.eq(t.dt.normalize())
    bad = t.isna() | (midnight & t.shift().ne(t + DAY - Q))
    usage = pd.to_numeric(raw.Usage_kWh, errors="coerce").astype(float)
    bad |= ~np.isfinite(usage) | (usage < 0)
    if bad.any():
        raise ValueError(
            f"Invalid timestamp, midnight order or usage at CSV line {int(bad.idxmax()) + 2}"
        )
    ends = (t + pd.to_timedelta(midnight.astype(int), unit="D")).dt.tz_localize(timezone)
    starts = ends - Q
    expected = pd.date_range(start, periods=96 * days, freq="15min", tz=timezone)
    mismatch = starts.ne(expected)
    if mismatch.any():
        raise ValueError(
            f"Gap, duplicate or out-of-order interval at CSV line {int(mismatch.idxmax()) + 2}"
        )
    return pd.DataFrame(
        {
            "raw_line": raw.index + 2,
            "raw_date": raw.date,
            "start_at": starts,
            "end_at": ends,
            "actual_kwh": usage,
        }
    )


def prepare(archive: Path, work: Path, reports: Path, cfg):
    if archive.is_file():
        payload = archive.read_bytes()
    else:
        with urlopen(URL, timeout=60) as response:
            payload = response.read()
    with ZipFile(io.BytesIO(payload)) as z:
        data = z.read("Steel_industry_data.csv")
    if digest(data) != CSV_SHA:
        raise ValueError(
            "The UCI CSV differs from the reviewed release. Check its schema and source."
        )
    raw = pd.read_csv(io.BytesIO(data), encoding="utf-8-sig")
    clean = normalize(raw, "2018-01-01", 365, cfg["timezone"])
    archive.parent.mkdir(parents=True, exist_ok=True)
    if not archive.exists():
        archive.write_bytes(payload)
    work.mkdir(exist_ok=True, parents=True)
    path = work / "intervals.csv"
    clean.to_csv(path, index=False)
    audit = {
        "source": SOURCE,
        "license": "CC BY 4.0 https://creativecommons.org/licenses/by/4.0/",
        "download_url": URL,
        "csv_sha256": CSV_SHA,
        "zip_sha256": digest(payload),
        "retrieved_utc": pd.Timestamp(archive.stat().st_mtime, unit="s", tz="UTC").isoformat(),
        "interpretation": "Interval ends. 00:00 immediately after 23:45 belongs to the following midnight.",
        "first_start": clean.start_at.iloc[0].isoformat(),
        "last_end": clean.end_at.iloc[-1].isoformat(),
        "rows": len(clean),
        "days": int(clean.start_at.dt.normalize().nunique()),
        "midnights_corrected": int(raw.date.str.endswith("00:00").sum()),
        "missing_kwh": int(raw.Usage_kWh.isna().sum()),
        "non_numeric_kwh": int(
            (raw.Usage_kWh.notna() & pd.to_numeric(raw.Usage_kWh, errors="coerce").isna()).sum()
        ),
        "duplicate_raw_rows": int(raw.duplicated().sum()),
        "duplicate_starts": int(clean.start_at.duplicated().sum()),
        "negative_kwh": int((clean.actual_kwh < 0).sum()),
        "raw_kwh": round(float(raw.Usage_kWh.sum()), 2),
        "clean_kwh": round(float(clean.actual_kwh.sum()), 2),
    }
    if audit["raw_kwh"] != audit["clean_kwh"]:
        raise ValueError("Consumption changed during normalization")
    save_json(reports / "audit.json", audit)
    save_json(
        work / "input.json", {"csv_sha256": CSV_SHA, "clean_sha256": digest(path.read_bytes())}
    )
    return audit


def load_usage(work, cfg):
    path = work / "intervals.csv"
    meta = json.loads((work / "input.json").read_text())
    if meta["csv_sha256"] != CSV_SHA or meta["clean_sha256"] != digest(path.read_bytes()):
        raise ValueError("Prepared data changed. Run prepare again.")
    data = pd.read_csv(path)
    index = pd.DatetimeIndex(pd.to_datetime(data.start_at, utc=True)).tz_convert(cfg["timezone"])
    return pd.Series(data.actual_kwh.to_numpy(), index=index, name="actual_kwh")


def calendar_day(date, cfg):
    return pd.Timestamp(date, tz=cfg["timezone"]).normalize()


def design(usage, first, last, cfg):
    """Use only known calendar fields and observations ending by each day's cutoff."""
    if not usage.index.is_unique or not usage.index.is_monotonic_increasing:
        raise ValueError("Expected unique ordered history")
    target = pd.date_range(first, last + DAY, freq="15min", inclusive="left")
    if (
        not len(target)
        or len(target) % 96
        or first != first.normalize()
        or last != last.normalize()
    ):
        raise ValueError("Expected complete target days")
    day = target.normalize()
    hh, mm = map(int, cfg["issue"].split(":"))
    issued = day - DAY + pd.Timedelta(hours=hh, minutes=mm)
    cut = issued - pd.Timedelta(minutes=cfg["delay_minutes"])
    slot = target.hour * 4 + target.minute // 15
    x = pd.DataFrame(
        {
            "slot": slot,
            "weekday": target.day_of_week,
            "sin_hour": np.sin(2 * np.pi * slot / 96),
            "cos_hour": np.cos(2 * np.pi * slot / 96),
            "weekend": (target.day_of_week >= 5).astype(int),
        },
        index=target,
    )
    for d in range(7):
        x[f"dow_{d}"] = (target.day_of_week == d).astype(int)
    # Lookup by clock time. Never fill a hole with a value from the future.
    for lag in (192, 671, 672):
        src = target - Q * lag
        if (src + Q > cut).any():
            raise ValueError("A feature is not available at the forecast cutoff")
        x[f"lag_{lag}"] = usage.reindex(src).to_numpy()
    # Window statistics are evaluated once per decision, shared by all 96 slots.
    unique_cuts = cut[::96]
    window = pd.DatetimeIndex(np.repeat(unique_cuts, 96)) - pd.to_timedelta(
        np.tile(np.arange(96, 0, -1) * 15, len(unique_cuts)), unit="min"
    )
    recent = usage.reindex(window).to_numpy().reshape(-1, 96)
    for n in (4, 96):
        x[f"mean_{n}"] = np.repeat(recent[:, -n:].mean(axis=1), 96)
        x[f"std_{n}"] = np.repeat(recent[:, -n:].std(axis=1), 96)
    if not np.isfinite(x.to_numpy()).all():
        raise ValueError("Incomplete or invalid measurement history for this forecast")
    stamp = pd.DataFrame(
        {"issued_at": issued, "cutoff_at": cut, "start_at": target, "end_at": target + Q}
    )
    return x, stamp
