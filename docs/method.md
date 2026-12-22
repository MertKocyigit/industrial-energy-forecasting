# Forecast protocol

## Reconstructing the meter

The [UCI release](https://archive.ics.uci.edu/dataset/851/steel+industry+energy+consumption) has 35,040 observations at a steel plant in South Korea. The original `date` column is day/month/year. In the raw file, each 23:45 row is followed by a 00:00 row carrying the same date. Sorting before correction would move this reading to the wrong end of each day.

1. Preserve the original line number and timestamp. Reject unparseable readings, negative or nonfinite energy and unexpected row counts.
2. Advance a midnight only when immediately preceded by 23:45 on its raw date. Treat meter times as interval ends. This is an interpretation of the file's ordering.
3. Localize in Asia/Seoul and subtract 15 minutes to obtain interval starts. Verify every start against the expected ordered grid, and reconcile total energy.

The [audit](../reports/audit.json) records 365 midnight corrections, 35,040 unique starts and an unchanged 959,636.71 kWh. The final interval ends at midnight on 1 January 2019 and belongs to 31 December. Training reads only the timestamp and `Usage_kWh`.

## One decision per day

For 1 November the issue is 31 October at 16:00 KST. We assume a 15-minute reporting delay. The last readable interval is 15:30–15:45. The 15:45–16:00 interval is still unavailable. This latency is a simulation assumption. All 96 predictions stay fixed.

| Feature | Availability |
|---|---|
| Quarter index, cyclic time, weekday indicators, weekend and day number within the week | Known calendar |
| Lags 192, 672 and 671 | Two days earlier, one week earlier and the following quarter of that week. Every source interval must end by the cutoff. |
| Means and population standard deviations of the last 4 and 96 quarters | Windows end at the cutoff and repeat for all targets in that forecast. |

The first seven days supply history. A one-day lag would leak later observations for evening targets. Reactive power, CO₂, power factors and the load category are excluded. Missing history fails explicitly. No backward filling or joins to future labels occur.

## Model selection

Each candidate trains once per fold. During the fold only observable history features advance. All rows of each target day stay together. There is a gap of one incomplete target day at each training boundary.

| Validation period, 2018 | Last training target | Quarters |
|---|---|---:|
| 1–31 July | 29 June | 2,976 |
| 1–31 August | 30 July | 2,976 |
| 1–30 September | 30 August | 2,880 |
| 1–30 October | 29 September | 2,880 |

The 31 October evening readings cannot participate in model selection for 1 November. The final fit covers target dates 8 January–30 October. For the 61 test days, the model stays fixed. Newly available meter readings can feed only later issues.

Candidates are last week's same interval, training-fold standardized Ridge with two penalties, and two histogram gradient boosting configurations. See [the exact settings](../configs/default.yaml). We disable early stopping and fix the seed and thread count. Negative predictions are clipped at zero. Both scoring and export use the resulting predictions at six decimal places. The lowest pooled interval MAE over 11,712 rows wins, with the weekly reference first on a tie.

The full audit changes every observation ending after 31 October at 15:45, repeats validation and fitting, and compares fold scores, chosen method, threshold and all 96 first-day values. It also recomputes each test forecast from a physically truncated history. See [tests](../tests/test_forecast.py).

## What the numbers measure

- Interval MAE averages the absolute difference between forecast and actual consumption in kWh over quarters.
- Daily MAE first sums the 96 values in each day, then averages absolute differences between daily totals.
- Peak hour is the highest sum of four quarters in a clock hour. The earliest predicted tie is scored against all tied measured peaks.
- The example threshold is the 90th percentile of raw quarter-hour energy through 30 October. A forecast is flagged only if strictly greater. A miss is a high observation with no flag. A false alarm is a flag without a high observation.
- The historical benchmark uses one fixed threshold. Dashboard changes are local scenarios and never alter the recorded benchmark.
