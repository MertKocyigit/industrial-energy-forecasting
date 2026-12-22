# Industrial Energy Forecasting System

[Explore the public dashboard](https://mertkocyigit.github.io/energy/) · [Evaluation](reports/findings.md) · [Local app and release checks](docs/app.md) · [Data and method](docs/method.md)

How much electricity will a steel plant use tomorrow? This historical replay issues one forecast at **16:00 Korea time** for the next calendar day's 96 quarter-hours. It compares the first issue with both metered energy and last week's same intervals. The dashboard opens without a login or a model download.

[![Daily forecast and observed energy on 5 November 2018](docs/dashboard.png)](https://mertkocyigit.github.io/energy/)

## What changed on unseen dates?

On 61 days in November and December 2018, gradient-boosted trees reduced mean absolute error per interval by **14.3%** relative to repeating last week. The model had lower daily interval MAE on 38 of the 61 days.

| Test measure | Last week | Selected model |
|---|---:|---:|
| Mean absolute error per quarter hour | 12.72 kWh | **10.91 kWh** |
| Mean absolute error of daily totals | 855.38 kWh | **778.42 kWh** |
| Correct peak hour | 7/61 | **10/61** |
| Missed intervals above 80.219 kWh | 315/369 | 339/369 |
| False positives | 374 | 118 |

**Important limitation.** At this illustrative threshold the model detected only 30 of 369 high-use intervals. Treat the chart as a planning exercise. It is unsuitable for operational alarms. [See the three largest daily misses](reports/findings.md#three-days-worth-inspecting).

## Run the dashboard locally

Use Python 3.13 from the repository root. On Windows, replace `python` with `py -3.13` to create the environment. Activation is optional if you invoke its Python executable directly.

```bash
python -m venv .venv
# PowerShell: .\.venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app/streamlit_app.py
```

Open the local URL printed by Streamlit. The bundled [forecast archive](demo/manifest.json) contains all 61 days. Try **5 November** with the default threshold, then compare **25 December**. See [app instructions](docs/app.md) for the static build, degraded-data behaviour and browser tests.

## Reproduce the forecast and reports

Use a fresh environment with the same Python version. The first run downloads the public UCI archive, verifies the CSV fingerprint and stores the source locally. No API keys are required.

```bash
python -m pip install -r requirements-dev.txt
python -m energy run --output work/reproduction
python -m pytest -q
```

For individual steps and the full raw-data audit, run these commands from the root. Output defaults to the working tree. Use the same `--output` across stages if working in a separate directory.

```bash
python -m energy prepare
python -m energy backtest
python -m energy train
python -m energy forecast --day 2018-11-01
python -m energy forecast
python -m energy evaluate
python -m energy export-demo
python -m pytest -q
```

| Stage | Reads | Produces |
|---|---|---|
| prepare | UCI ZIP or `--archive PATH` | Normalized local measurements and [audit](reports/audit.json) |
| backtest | Expanding historical windows | [Fold scores](reports/validation.csv), [ranking](reports/ranking.csv), chosen method |
| train | Complete targets through 30 October | Local fitted estimator, feature order, training threshold and version |
| forecast | As-of features and frozen method | One first-issue CSV per target day, with a checksum |
| evaluate | Complete issue set and aligned observations | [Metrics](reports/metrics.csv), [daily errors](reports/daily.csv), [hourly profile](reports/hourly_mae.csv), [diagnostics](reports/diagnostics.png) |
| export-demo | Validated, complete issue set | `demo/forecasts.csv`, `actuals.csv`, `manifest.json` |

The pipeline accepts `--config configs/default.yaml`. A separate output directory keeps comparisons isolated. A conflicting forecast for the same day and model version fails instead of replacing the original. Only load model files you trained locally. The public app never loads a serialized model.

## Verification

`python -m pytest -q` covers time correction, as-of features, invalid inputs, alert and peak definitions, an offline synthetic end-to-end run, the committed archive, broken days and the Streamlit entry point. The raw UCI cutoff/replay test runs when `work/intervals.csv` exists after the default prepare stage. The [browser check](tools/check_browser.py) exercises the rendered UI separately.

## Data credit

V E, S., Shin, C., & Cho, Y. (2021). [Steel Industry Energy Consumption](https://doi.org/10.24432/C52G8C). UCI Machine Learning Repository, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The demo reindexes interval ends in Korea time, extracts November–December records and adds model and reference predictions. One site and one year of historical data do not establish generalization to other plants or current operations.
