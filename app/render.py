"""A single client-side view for Streamlit and the self-contained Pages build."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from .archive import load_package

APP = Path(__file__).resolve().parent
ROOT = APP.parent


def payload(directory):
    archive = load_package(directory)
    meta = archive.manifest
    days = {}
    for date, day in archive.days.items():
        entry = {"error": day.error, "actualError": day.actual_error}
        if not day.error:
            f = day.intervals
            entry.update(
                issued=f.issued_at.iloc[0].strftime("%d %b %Y · %H:%M"),
                cutoff=f.cutoff_at.iloc[0].strftime("%H:%M"),
                forecast=f.forecast_kwh.tolist(),
                baseline=f.baseline_kwh.tolist(),
                actual=[float(v) if math.isfinite(v) else None for v in f.actual_kwh],
            )
        days[date.isoformat()] = entry
    return {"days": days, "version": meta["model_version"], "threshold": meta["threshold_kwh"]}


def dashboard(directory=ROOT / "demo"):
    # Embed only JSON with escaped tag delimiters, never executable data or remote scripts.
    data = json.dumps(payload(directory), allow_nan=False, separators=(",", ":")).replace(
        "<", r"\u003c"
    )
    return "\n".join(
        [
            "<style>",
            (APP / "style.css").read_text(encoding="utf8"),
            "</style>",
            (APP / "panel.html").read_text(encoding="utf8"),
            "<script>(() => {",
            "const parentElement = document;",
            "const archive = " + data + ";",
            (APP / "panel.js").read_text(encoding="utf8"),
            "})()</script>",
        ]
    )


def build(dest, directory=ROOT / "demo"):
    dest.parent.mkdir(parents=True, exist_ok=True)
    head = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="description" content="Explore 61 days of day-ahead electricity forecasts and metered consumption at a South Korean steel plant.">
<title>Steelworks · Day-ahead energy</title><style>body{margin:0;background:#f3f6f7}</style></head>
<body><main><noscript>Enable JavaScript to explore the archived forecasts.</noscript>
"""
    dest.write_text(
        head + dashboard(directory) + "\n</main></body></html>\n", encoding="utf-8", newline="\n"
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=ROOT / "dist/index.html")
    args = ap.parse_args()
    build(args.out)
    print(args.out)
