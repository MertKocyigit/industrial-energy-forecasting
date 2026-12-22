import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from app.archive import PackageError, load_package, summary
from app.render import build, payload

DEMO = Path("demo")


@pytest.fixture
def package(tmp_path):
    m = json.loads((DEMO / "manifest.json").read_text())
    m["end_date"] = "2018-11-02"
    (tmp_path / "manifest.json").write_text(json.dumps(m))
    for name in ["forecasts.csv", "actuals.csv"]:
        pd.read_csv(DEMO / name).iloc[:192].to_csv(tmp_path / name, index=False)
    return tmp_path


def test_committed_data_and_metrics():
    a = load_package(DEMO)
    assert len(a.days) == 61
    for key in ["forecasts", "actuals"]:
        assert (
            hashlib.sha256((DEMO / (key + ".csv")).read_bytes()).hexdigest()
            == a.manifest[key + "_sha256"]
        )
    for day in a.days.values():
        assert not day.error and not day.actual_error
        assert len(day.intervals) == 96 and not day.intervals.actual_kwh.isna().any()
    df = pd.concat([day.intervals for day in a.days.values()])
    assert len(df) == 5856
    metrics = pd.read_csv("reports/metrics.csv").query("period=='all'").set_index("method")
    for method, col in [("weekly", "baseline_kwh"), ("selected", "forecast_kwh")]:
        pred, actual = df[col], df.actual_kwh
        limit = a.manifest["threshold_kwh"]
        row = metrics.loc[method]
        assert abs((pred - actual).abs().mean() - row.slot_mae_kwh) < 1e-6
        assert (
            abs((pred - actual).groupby(df.start_at.dt.date).sum().abs().mean() - row.daily_mae_kwh)
            < 1e-6
        )
        assert ((pred > limit) & (actual <= limit)).sum() == row.false_alarms
        assert ((pred <= limit) & (actual > limit)).sum() == row.missed
        assert (actual > limit).sum() == row.observed_above


@pytest.mark.parametrize(
    "problem",
    ["missing", "duplicate", "negative", "version", "shuffled", "cutoff", "nan", "misaligned"],
)
def test_damaged_day_not_shown(package, problem):
    path = package / "forecasts.csv"
    f = pd.read_csv(path)
    if problem == "missing":
        f = f.drop(index=1)
    elif problem == "duplicate":
        f.loc[1] = f.loc[0]
    elif problem == "negative":
        f.loc[0, "forecast_kwh"] = -1
    elif problem == "version":
        f.loc[0, "model_version"] = "other"
    elif problem == "shuffled":
        f.iloc[[0, 1]] = f.iloc[[1, 0]].to_numpy()
    elif problem == "cutoff":
        f.loc[0, "cutoff_at"] = f.loc[0, "issued_at"]
    elif problem == "nan":
        f.loc[0, "baseline_kwh"] = np.nan
    else:
        f.loc[0, "end_at"] = f.loc[1, "end_at"]
    f.to_csv(path, index=False)
    first, second = load_package(package).days.values()
    assert first.error and first.intervals.empty
    assert not second.error and len(second.intervals) == 96


@pytest.mark.parametrize(
    "field,value",
    [("timezone", "UTC"), ("schema_version", 2), ("threshold_kwh", -1), ("end_date", "2017-12-01")],
)
def test_bad_schema(package, field, value):
    path = package / "manifest.json"
    meta = json.loads(path.read_text())
    meta[field] = value
    path.write_text(json.dumps(meta))
    with pytest.raises(PackageError):
        load_package(package)


def test_missing_tz(package):
    path = package / "forecasts.csv"
    f = pd.read_csv(path)
    f.loc[0, "start_at"] = "2018-11-01T00:00:00"
    f.to_csv(path, index=False)
    with pytest.raises(PackageError, match="offset"):
        load_package(package)


def test_observation_gap_is_never_zero(package):
    path = package / "actuals.csv"
    df = pd.read_csv(path)
    df.drop(index=1).iloc[::-1].to_csv(path, index=False)
    day = payload(package)["days"]["2018-11-01"]
    assert day["actual"][1] is None and day["actual"][2] == df.actual_kwh[2]
    path.unlink()
    broken = payload(package)["days"]["2018-11-01"]
    assert broken["actualError"] and broken["actual"] == [None] * 96
    assert broken["forecast"] == day["forecast"]


def test_reference_threshold_and_static_build(package):
    a = load_package(package)
    d = next(iter(a.days.values()))
    low = summary(d.intervals, 0)
    high = summary(d.intervals, 1e6)
    assert low.total_kwh == high.total_kwh and low.peak_hours == high.peak_hours
    assert low.above and not high.above
    build(package / "build/index.html", package)
    doc = (package / "build/index.html").read_text(encoding="utf8")
    assert "2018-11-01" in doc and "2018-11-03" not in doc
    assert "script src=" not in doc and "fetch(" not in doc


def test_streamlit_entrypoint():
    test = AppTest.from_file(str(Path("app/streamlit_app.py").resolve()), default_timeout=15).run()
    assert not test.exception and not test.error


def test_planning_sheet_matches_dashboard():
    archive = load_package(DEMO)
    sheet = pd.read_csv("reports/day_ahead.csv", keep_default_na=False).set_index("date")
    assert len(sheet) == len(archive.days)
    for date, day in archive.days.items():
        row = sheet.loc[date.isoformat()]
        result = summary(day.intervals, archive.manifest["threshold_kwh"])
        assert row.peak_hours.split() == [f"{h:02}:00" for h in result.peak_hours]
        assert row.above_starts_kst.split() == [value[:5] for value in result.above]
        assert row.above_count == len(result.above)
        assert abs(row.forecast_kwh - result.total_kwh) < 1e-6
        np.testing.assert_allclose(
            [row[f"h{h:02}_kwh"] for h in range(24)],
            day.intervals.forecast_kwh.to_numpy().reshape(24, 4).sum(axis=1),
            rtol=0,
            atol=1e-6,
        )
