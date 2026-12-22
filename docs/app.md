# Energy desk • dashboard guide

[Streamlit Community Cloud](https://mertkocyigit-steel-energy.streamlit.app/) · [GitHub Pages](https://mertkocyigit.github.io/energy/) · [Desktop preview](dashboard.png) · [Mobile preview](mobile.png)

The Streamlit application and the static public page share the same Python archive validator, chart component, styling, threshold logic and data. Streamlit mounts the component with the validated archive as data. For GitHub Pages the build embeds that validated archive directly into one self-contained HTML file. The static release needs neither an account nor a Python server at visit time. No cold start retrains the model or fetches measurements.

## Local setup

From the root after cloning, in Windows PowerShell:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app/streamlit_app.py
```

On a system with Python 3.13 available as `python`, follow the [root instructions](../README.md#run-the-dashboard-locally). In an activated environment, `python -m app.render` builds `dist/index.html`. It works directly from disk with JavaScript enabled.

## Check a decision

1. Select an archived date or step through dates with the arrows. The label under the plot shows the issue time and measurement cutoff. All dates use Korea time.
2. Compare the 96 horizontal steps of the forecast with the observed series or last week's readings. Each step covers 15 minutes. Hover or inspect the accessible table for exact values.
3. Move the threshold or type a value. Forecasts strictly above it have orange markers. The interval count, missed spike count and false alerts change. The original forecast, total and peak remain fixed. Use Reset to restore the example threshold.
4. Choose **Review intervals** to filter the table to exceedances. **Download day CSV** always includes the complete day and comparison data, regardless of visible series.
5. Open another browser session. It starts independently on 5 November at the original threshold, with no state shared across users.

Expected results at 80.219 kWh per quarter hour:

| KST date | Daily total, kWh | Peak hour | Above |
|---|---:|---|---:|
| 1 Nov 2018 | 3,273.83 | 11:00–12:00 | 0 |
| 3 Nov 2018 | 2,317.26 | 09:00–10:00 | 0 |
| 5 Nov 2018 | 3,626.14 | 10:00–11:00 | 18 |
| 31 Dec 2018 | 2,977.46 | 09:00–10:00 | 0 |

## File contract and failure handling

[The manifest](../demo/manifest.json) identifies the schema, fitted method, data and configuration versions, timezone, date range, threshold and file fingerprints. The public release is generated from a committed package. The dashboard reads no raw data or model binaries.

- `forecasts.csv` contains the issue and cutoff timestamps, interval bounds, forecast, weekly reference and model version. Require 96 unique ordered quarters per day from midnight, with Seoul offsets and a consistent model version.
- `actuals.csv` is joined by interval start. Missing readings leave gaps and disable daily error calculations. Missing or corrupt observations keep the original forecasts accessible.
- Malformed timestamps or incompatible metadata stop the load with an error. A missing, duplicated, invalid or misordered forecast interval suppresses that day's totals and lets users select intact days.
- A changed forecast on a previously issued model/day must be given a new version. Restore the last verified package if an update fails.

## Release and parity check

1. Run the pipeline and tests. Run `python -m app.render` and inspect the build locally. No external JavaScript, chart service or data credentials are required.
2. Publish the generated file at `energy/index.html` in the portfolio's Pages source. Keep the source-code link and one portfolio card. Roll back by restoring the previous verified HTML and corresponding package revision.
3. Install `playwright==1.66.1` in a test environment with Chrome available. Start Streamlit. From another shell in the root, run:

```bash
python -m tools.check_browser --full http://localhost:8501 https://mertkocyigit-steel-energy.streamlit.app/ https://mertkocyigit.github.io/energy/
```

Adjust the local port to the one printed by Streamlit. Each target starts in an isolated browser context. The test checks the model version and default threshold, then compares all 5,856 displayed forecasts, time intervals, measurements, weekly reference values, daily totals, peak times and threshold lists against the exported package. It exercises toggles, navigation, filtering, reset, CSV export, independent sessions and narrow screens. With `--full` omitted the check runs on six dates. The browser dependency is separate from the app runtime.

## Streamlit Community Cloud

Deploy the public GitHub repository `MertKocyigit/industrial-energy-forecasting` from `main` with `app/streamlit_app.py` as the entry point. In [Advanced settings](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy), select Python 3.13. The root `requirements.txt` supplies the dashboard dependencies. Leave secrets empty. The committed `demo/` directory contains the complete replay.

The browser check looks for the dashboard in the page and its frames. An account prompt or a host page without the dashboard fails the check. Compare 1 November, Saturday 3 November, 5 November and 31 December against the table above, then repeat after rebooting the app. If Community Cloud shows its [sleep screen](https://docs.streamlit.io/deploy/streamlit-community-cloud/manage-your-app#app-hibernation), wake the app and run the check again. Record a wake-up test separately from a manual reboot.

The first public deployment ran on Python 3.13.18 and Streamlit 1.69.0. The [browser test at deployment](https://github.com/MertKocyigit/industrial-energy-forecasting/blob/b160d078bba09cd06bec237ee0fc37a0fc4db756/tools/check_browser.py) passed in fresh sessions without signing in. Across 61 days, both the hosted and local apps matched all 5,856 forecast intervals in the archive. The checks included CSV contents, threshold changes, independent sessions and a 375-pixel viewport.
