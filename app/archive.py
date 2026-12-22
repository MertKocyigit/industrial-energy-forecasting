"""Validate an exported P6 package without importing the forecasting pipeline."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

ZONE = "Asia/Seoul"
STEP = pd.Timedelta(minutes=15)
FORECAST_COLUMNS = {
    "issued_at",
    "cutoff_at",
    "start_at",
    "end_at",
    "forecast_kwh",
    "baseline_kwh",
    "model_version",
}
ACTUAL_COLUMNS = {"start_at", "actual_kwh"}


class PackageError(ValueError):
    """The archive cannot be interpreted safely."""


@dataclass(frozen=True)
class Day:
    intervals: pd.DataFrame
    error: str = ""
    actual_error: str = ""


@dataclass(frozen=True)
class Archive:
    manifest: dict
    days: dict[date, Day]


@dataclass(frozen=True)
class Summary:
    total_kwh: float
    peak_kwh: float
    peak_hours: tuple[int, ...]
    above: tuple[str, ...]


def _manifest(path: Path) -> dict:
    try:
        meta = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise PackageError("Cannot read manifest.json. Restore the exported package.") from exc
    if (
        not isinstance(meta, dict)
        or type(meta.get("schema_version")) is not int
        or meta["schema_version"] != 1
    ):
        raise PackageError("Expected manifest schema version 1.")
    if meta.get("timezone") != ZONE:
        raise PackageError(f"Expected the {ZONE} time zone.")
    for key in ("model_version", "source", "data_version", "config_version"):
        if not isinstance(meta.get(key), str) or not meta[key].strip():
            raise PackageError(f"Missing manifest field {key}.")
    threshold = meta.get("threshold_kwh")
    if type(threshold) not in (int, float) or not np.isfinite(float(threshold)) or threshold < 0:
        raise PackageError("Expected a finite, non-negative example threshold.")
    try:
        first, last = (date.fromisoformat(meta[k]) for k in ("start_date", "end_date"))
    except (KeyError, TypeError, ValueError) as exc:
        raise PackageError("Invalid archive dates. Expected YYYY-MM-DD.") from exc
    if not date(2018, 1, 1) <= first <= last <= date(2018, 12, 31):
        raise PackageError("Expected an ordered date range in the 2018 steel plant archive.")
    return meta


def _read(path: Path, columns: set[str]) -> pd.DataFrame:
    try:
        frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    except (OSError, UnicodeError, pd.errors.ParserError, pd.errors.EmptyDataError) as exc:
        raise PackageError(f"Cannot read {path.name}. Restore the exported package.") from exc
    if set(frame.columns) != columns:
        raise PackageError(f"Unexpected columns in {path.name}. Check the package version.")
    for name in columns:
        if name.endswith("_at"):
            raw = frame[name]
            parsed = pd.to_datetime(raw, format="ISO8601", utc=True, errors="coerce")
            if parsed.isna().any() or not raw.str.endswith("+09:00").all():
                raise PackageError(f"{name} in {path.name} must include the +09:00 Seoul offset.")
            frame[name] = parsed.dt.tz_convert(ZONE)
        elif name.endswith("_kwh"):
            frame[name] = pd.to_numeric(frame[name], errors="coerce").astype(float)
    return frame


def _forecast_error(rows: pd.DataFrame, midnight: pd.Timestamp, version: str) -> str:
    if rows["start_at"].duplicated().any():
        return "Duplicate forecast intervals."
    if len(rows) != 96:
        return f"Found {len(rows)} of 96 forecast intervals."
    grid = pd.date_range(midnight, periods=96, freq=STEP)
    if not (rows["start_at"] == grid).all() or not (rows["end_at"] == grid + STEP).all():
        return "Expected 96 ordered quarter-hours from midnight to midnight."
    issued = midnight - pd.Timedelta(hours=8)
    if not rows["issued_at"].eq(issued).all() or not rows["cutoff_at"].eq(issued - STEP).all():
        return "Expected the previous day's 16:00 issue and 15:45 measurement cutoff."
    if not rows["model_version"].eq(version).all():
        return "Forecast model version differs from the manifest."
    values = rows[["forecast_kwh", "baseline_kwh"]].to_numpy()
    if not np.isfinite(values).all() or (values < 0).any():
        return "Forecast and reference values must be finite and non-negative."
    return ""


def _align_actuals(rows: pd.DataFrame, observed: pd.DataFrame) -> str:
    """A damaged observation file must never suppress an otherwise valid forecast."""
    rows["actual_kwh"] = np.nan
    if observed.empty:
        return ""
    if (
        observed["start_at"].duplicated().any()
        or not observed["start_at"].isin(rows["start_at"]).all()
    ):
        return "Duplicate or misaligned measurements. Comparison unavailable."
    values = observed.set_index("start_at")["actual_kwh"]
    valid = np.isfinite(values) & (values >= 0)
    rows["actual_kwh"] = rows["start_at"].map(values.where(valid))
    return ""


def load_package(directory: Path) -> Archive:
    """Keep unaffected days selectable and align observations by timestamp only."""
    meta = _manifest(directory / "manifest.json")
    calendar = pd.date_range(meta["start_date"], meta["end_date"], tz=ZONE, freq="D")
    forecasts = _read(directory / "forecasts.csv", FORECAST_COLUMNS)
    if not forecasts["start_at"].dt.normalize().isin(calendar).all():
        raise PackageError("Forecast dates fall outside the manifest period.")
    groups = dict(tuple(forecasts.groupby(forecasts["start_at"].dt.date)))
    actual_groups = {}
    actual_error = ""
    try:
        actuals = _read(directory / "actuals.csv", ACTUAL_COLUMNS)
        if not actuals["start_at"].dt.normalize().isin(calendar).all():
            raise PackageError("Measurement dates fall outside the manifest period.")
        actual_groups = dict(tuple(actuals.groupby(actuals["start_at"].dt.date)))
    except PackageError as exc:
        actual_error = str(exc)

    days = {}
    for midnight in calendar:
        key = midnight.date()
        rows = groups.get(key, forecasts.iloc[:0]).copy().reset_index(drop=True)
        error = _forecast_error(rows, midnight, meta["model_version"])
        if error:
            days[key] = Day(pd.DataFrame(), error=error)
            continue
        observed = actual_groups.get(key, pd.DataFrame())
        issue = actual_error or _align_actuals(rows, observed)
        if actual_error:
            rows["actual_kwh"] = np.nan
        starts = rows["start_at"].dt.strftime("%H:%M")
        ends = rows["end_at"].dt.strftime("%H:%M").replace("00:00", "24:00")
        rows["interval"] = starts + "–" + ends
        days[key] = Day(rows, actual_error=issue)
    return Archive(meta, days)


def summary(rows: pd.DataFrame, threshold: float) -> Summary:
    """Use unrounded quarter-hour kWh. A tie includes every matching clock hour."""
    values = rows["forecast_kwh"].to_numpy()
    if len(values) != 96 or not np.isfinite(values).all() or (values < 0).any():
        raise ValueError("Daily summaries require 96 valid forecasts.")
    if not np.isfinite(threshold) or threshold < 0:
        raise ValueError("Choose a finite, non-negative threshold.")
    hourly = values.reshape(24, 4).sum(axis=1).round(6)
    return Summary(
        total_kwh=float(values.sum()),
        peak_kwh=float(hourly.max()),
        peak_hours=tuple(np.flatnonzero(hourly == hourly.max()).tolist()),
        above=tuple(rows.loc[values > threshold, "interval"]),
    )
