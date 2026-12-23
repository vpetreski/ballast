# Model card: scenarios-fcd06bddd735

Written by `./check train`. Do not edit: a test compares it with [`model/backtest.json`](model/backtest.json).

**All data is synthetic.** The island does not exist, so neither does its past. The numbers below say how well the model
knows an invented world, not how well it would do in a real one.

| | |
|---|---|
| Answers | how much of the fleet's rated power is still there at the end of the next four hours, for the fleet and per district |
| Needs | each home's last report, and the hour of the day. No weather forecast |
| Remembers | the last 364 days, each as one scenario for each of the six periods of the day |
| Kept as | whole numbers in JSON; the version is the SHA-256 of the file |
| Judged on | 2,184 forecasts for the 364 days after those, learning again every four weeks |

## Against the baselines

Shares of the rated power of all homes. "Kept" means that at least the promised power was there: it should be 90, 50 and
10 %. Pinball loss is the average over the three quantiles, times 100; lower is better. The interval draws whole weeks
again (block bootstrap), because neighbouring days share their weather.

| Method | Pinball loss | P10 promised | P10 kept | 95 % interval | Missing when broken | P50 kept | P90 kept |
|---|---:|---:|---:|---:|---:|---:|---:|
| nameplate | 8.566 | 100.0 % | **0.0 %** | 0.0 to 0.0 | 17.1 % | 0.0 % | 0.0 % |
| eligible now | 4.182 | 91.2 % | **0.0 %** | 0.0 to 0.0 | 8.4 % | 0.0 % | 0.0 % |
| last period | 1.425 | 76.5 % | **87.2 %** | 84.4 to 89.9 | 2.7 % | 48.4 % | 11.3 % |
| last week | 1.254 | 77.9 % | **87.4 %** | 84.0 to 90.3 | 3.7 % | 50.6 % | 11.8 % |
| usual for the hour | 1.062 | 78.5 % | **85.7 %** | 81.7 to 89.3 | 3.5 % | 45.1 % | 9.4 % |
| gradient boosting | 0.428 | 81.1 % | **87.5 %** | 85.6 to 89.3 | 1.6 % | 47.8 % | 12.3 % |

Only the period from 18:00 to 22:00, the hardest one:

| Method | Pinball loss | P10 promised | P10 kept | 95 % interval | Missing when broken | P50 kept | P90 kept |
|---|---:|---:|---:|---:|---:|---:|---:|
| nameplate | 10.203 | 100.0 % | **0.0 %** | 0.0 to 0.0 | 20.4 % | 0.0 % | 0.0 % |
| eligible now | 9.556 | 98.7 % | **0.0 %** | 0.0 to 0.0 | 19.1 % | 0.0 % | 0.0 % |
| last period | 1.681 | 72.5 % | **82.7 %** | 75.8 to 88.7 | 4.4 % | 40.9 % | 9.1 % |
| last week | 1.942 | 71.6 % | **85.7 %** | 79.7 to 90.7 | 4.5 % | 49.2 % | 12.9 % |
| usual for the hour | 1.672 | 72.5 % | **82.1 %** | 75.5 to 88.2 | 4.3 % | 40.4 % | 8.2 % |
| gradient boosting | 1.227 | 74.0 % | **84.6 %** | 78.6 to 90.1 | 2.7 % | 43.1 % | 10.2 % |

"Last period" and "last week" are the share that was kept then, plus the quantiles of the error this made during the past
year. "Usual for the hour" is the quantiles of the past year at the same hour. Gradient boosting (scikit-learn) sees the
hour, the share of eligible homes and the distribution of their charge, which is all the running service knows too.

## Three ways to add up homes

The same chances for the same homes, added up differently.

| Method | Pinball loss | P10 promised | P10 kept | 95 % interval | Missing when broken | P50 kept | P90 kept |
|---|---:|---:|---:|---:|---:|---:|---:|
| **joint scenarios** (shipped) | 0.375 | 81.4 % | **90.9 %** | 89.1 to 92.6 | 2.2 % | 50.4 % | 6.9 % |
| independent homes | 0.49 | 82.5 % | **83.2 %** | 80.5 to 85.7 | 2.9 % | 71.9 % | 45.1 % |
| sum of homes' quantiles | 1.31 | 68.3 % | **35.0 %** | 34.3 to 35.7 | 0.7 % | 1.8 % | 0.0 % |
| sum of districts' quantiles | 0.456 | 80.4 % | **94.9 %** | 93.9 to 95.9 | 2.8 % | 14.8 % | 0.9 % |

From 18:00 to 22:00:

| Method | Pinball loss | P10 promised | P10 kept | 95 % interval | Missing when broken | P50 kept | P90 kept |
|---|---:|---:|---:|---:|---:|---:|---:|
| **joint scenarios** (shipped) | 1.328 | 73.5 % | **83.5 %** | 76.9 to 89.6 | 2.9 % | 43.1 % | 9.1 % |
| independent homes | 1.839 | 79.2 % | **57.7 %** | 48.4 to 66.8 | 4.5 % | 48.4 % | 42.3 % |
| sum of homes' quantiles | 5.194 | 0.0 % | **100.0 %** | 100.0 to 100.0 | 0.0 % | 3.3 % | 0.3 % |
| sum of districts' quantiles | 1.34 | 72.7 % | **87.4 %** | 81.9 to 92.3 | 2.7 % | 43.7 % | 3.3 % |

## Hour by hour

"Other worlds" repeats the backtest in 10 histories with other seeds: it shows whether a row is off because of the
model or because of the weather of this one year.

| Starts | P10 promised | P10 kept | 95 % interval | Kept in other worlds, mean | from, to | Eligible homes seen |
|---|---:|---:|---:|---:|---:|---:|
| 18:00 | 73.5 % | 83.5 % | 76.9 to 89.6 | 89.0 % | 83.5 to 92.6 | 87.2 to 99.6 % |
| 22:00 | 60.2 % | 89.6 % | 85.7 to 93.1 | 90.3 % | 87.6 to 92.3 | 59.6 to 95.3 % |
| 02:00 | 61.6 % | 95.6 % | 93.1 to 97.8 | 94.6 % | 93.4 to 95.6 | 40.7 to 74.2 % |
| 06:00 | 97.9 % | 95.3 % | 92.9 to 97.5 | 93.8 % | 91.2 to 95.6 | 98.6 to 99.6 % |
| 10:00 | 97.8 % | 90.9 % | 87.1 to 94.2 | 91.8 % | 88.5 to 94.2 | 98.3 to 99.6 % |
| 14:00 | 97.4 % | 90.4 % | 86.8 to 93.4 | 92.1 % | 90.1 to 94.2 | 94.7 to 99.6 % |

The 90.9 % of the whole day is an average of errors that cancel. 90 % lies outside the interval in 3 of the 6 periods:
too few promises were kept at 18:00, too many at 02:00 and 06:00.

## The fleet a run of this repository starts with

All homes healthy and 80 % charged at 18:00, as shares of their rated power:

| Homes | P10 | P50 | P90 |
|---|---:|---:|---:|
| 50 | 76.0 % | 86.0 % | 94.0 % |
| 2,000 | 78.2 % | 86.0 % | 90.5 % |
| 10,000 | 78.2 % | 85.8 % | 90.1 % |

## Limits

- The past was invented. A real fleet needs a real one, and this card again.
- No seasons, no weather forecast, no weekday: a weekend and a heat wave are in the scenarios, but nobody tells the model
  that one is coming.
- A year of evenings is 364 scenarios. The P10 is about the 36th worst of them, and says little about the worst day in ten years.
- It does not know a home as an individual. A household that always empties its battery looks like any other with that charge.
- One scenario moves all homes by the same amount. Apart from outages, districts have no weather of their own.

## Assumptions of the synthetic past

Explained one by one in [`training/synthetic.py`](training/synthetic.py).

| Assumption | Value |
|---|---:|
| `seed` | 20261222 |
| `homes` | 2000 |
| `days` | 728 |
| `temperature_c` | 25.0 |
| `temperature_sd` | 3.0 |
| `temperature_memory` | 0.8 |
| `clearness` | 0.75 |
| `clearness_sd` | 0.2 |
| `clearness_memory` | 0.5 |
| `clearness_district_sd` | 0.07 |
| `load_kwh_per_day` | 10.0 |
| `load_home_sd` | 0.4 |
| `load_day_sd` | 0.25 |
| `load_slot_sd` | 0.5 |
| `weekend` | 1.1 |
| `cooled_share` | 0.6 |
| `cooling_per_c` | 0.08 |
| `charge_limit` | 0.8 |
| `solar_kwp` | 4.0 |
| `solar_home_sd` | 0.3 |
| `solar_peak` | 0.75 |
| `night_kw` | 2.5 |
| `home_offline` | once in 45 days, for 6 hours on average |
| `district_offline` | once in 60 days, for 3 hours on average |
| `island_offline` | once in 90 days, for 2 hours on average |
| `fault` | once in 500 days, for 96 hours on average |
