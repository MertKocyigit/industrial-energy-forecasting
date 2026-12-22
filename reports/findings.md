# Where the forecast helps and where it fails

## Model choice before the test

| Method | Pooled MAE, kWh / quarter hour |
|---|---:|
| Weekly repeat | 13.014 |
| Ridge, α = 1 | 13.729 |
| Ridge, α = 100 | 13.740 |
| Boosted trees, depth 4 | 11.093 |
| **Boosted trees, depth 6** | **10.642** |

The depth-six candidate won all four [validation periods](validation.csv). The selected configuration uses 140 iterations and a 0.06 learning rate. Its 17 negative validation predictions were clipped before scoring. The November–December test was reserved until selection was fixed.

## Held-out performance

![First forecast, worst day and error by hour](diagnostics.png)

| Segment | Days | Weekly interval MAE | Selected interval MAE | Weekly daily MAE | Selected daily MAE |
|---|---:|---:|---:|---:|---:|
| Full test | 61 | 12.72 | 10.91 | 855.38 | 778.42 |
| Weekdays | 43 | 13.51 | 11.83 | 807.93 | 794.09 |
| Weekends | 18 | 10.84 | 8.69 | 968.74 | 741.00 |
| November | 30 | 14.96 | 11.73 | 969.03 | 834.94 |
| December | 31 | 10.56 | 10.11 | 745.40 | 723.73 |

All errors are in kWh. The model improves interval MAE by 14.3% and daily MAE by 9.0%. It gets the peak hour right on 10 days versus 7 for the weekly reference. At 15:00–16:00 the model's interval MAE is highest at 22.11 kWh. During 00:00–08:00 the weekly reference wins in every hourly group. [Hourly data](hourly_mae.csv) · [Daily data](daily.csv)

At the 80.219 kWh example threshold, false alerts fall from 374 to 118 while missed high-use intervals rise from 315 to 339. The model catches only **8.1%** of the 369 observed exceedances. Its smoother forecasts improve average error but suppress many peaks. Forty negative test values were clipped to zero. These results do not support relying on the model for alarms or peak scheduling.

## Three days worth inspecting

| Day | Forecast total | Meter total | Absolute miss |
|---|---:|---:|---:|
| 25 Dec | 3,081.36 | 350.50 | 2,730.86 |
| 31 Dec | 2,977.46 | 339.08 | 2,638.38 |
| 13 Nov | 2,550.23 | 4,726.84 | 2,176.61 |

The first two dates show near-flat consumption. Their largest individual readings were only 5.04 and 4.21 kWh. Both methods overpredicted these days. The opposite happened on 13 November, when the model missed all 29 threshold exceedances and the actual peak interval reached 130.46 kWh. The source contains no verified advance shift or shutdown schedule, so these are patterns, not proven operational causes.

A future study could evaluate schedule information available at issue time and a separate exceedance model on a new holdout. The present test set should not be reused to tune those ideas. [Full metrics](metrics.csv) · [Largest misses](worst_days.csv) · [Method](../docs/method.md)
