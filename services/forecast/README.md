# forecast

Says how much power the fleet can promise for the next four hours, so that the promise is kept nine times in ten.
Over the whole day it is; in the evening less often, and at night more often ([below](#nine-in-ten-is-an-average)).
The P10 it publishes is what the market sells; the number on the batteries' labels is not.

## Why Python

The work is arithmetic on arrays and an argument about data, and this is where both are at home: NumPy, scikit-learn, and a
backtest that reads like its description. The running service keeps only NumPy from that; scikit-learn stays in the
training. mypy in strict mode, ruff and Hypothesis give back most of what a compiler would.

## How it works

```mermaid
flowchart LR
  S[device.state.v1] --> H[newest report<br/>of each home]
  C[sim.clock.v1] --> D
  E[grid.events.v1] --> D
  M[(model.json<br/>364 remembered days)] --> J
  H --> J[joint scenarios] --> Q[quantiles] --> D{due?}
  D -->|one transaction| O[forecast.availability.v1]
  O -->|what was already said| D
  Q --> A[GET /v1/forecast]
```

| File | What it is |
|---|---|
| [`model.py`](src/forecast/model.py) | From homes to quantiles. Pure. |
| [`fleet.py`](src/forecast/fleet.py) | The newest report of each home, and which homes count. Pure. |
| [`desk.py`](src/forecast/desk.py) | When a forecast is due. Pure: it is told the time. |
| [`service.py`](src/forecast/service.py) | Kafka, in one thread. |
| [`training/`](training) | The synthetic past, the fit, the backtest, the model card. Not in the container. |

**A home counts** if it is healthy and can give its rated power for 15 minutes without touching the household's floor: the
rule by which dispatch arms. `spare` is what it has beyond that.

**A scenario** is one remembered day, reduced to two things: one number for how much harder or easier than usual the day was
on all batteries, and for each district the share of homes that could be reached. The usual is a curve: how likely a home with so much to
spare lasts to the end of the period. For each of the 364 scenarios every home of the live fleet is there or not, the homes are
added up, and the P10, P50 and P90 are read off the 364 sums.

**A forecast is published** when 90 % of the expected homes are known and no new one has appeared for five seconds, or at once when all are; one
hour before a period starts, or immediately for the period that is already running at the start. It is revised until the period starts
if the P10 moves by more than 5 %, but not in the middle of a grid event.

**State.** There is no database. The homes and the clock are in compacted topics, and what was already published is in
the output topic, so a start reads all of them from the beginning. The fleet and its districts leave in one Kafka transaction. A revision
therefore exists whole or not at all, and `forecast-<period>-<scope>-r<revision>` never names two different forecasts. The
transaction also shuts out an older instance that is still running.

### `GET /v1/forecast`

The quantiles for the fleet and each district as of now, the model version, the inputs (homes expected, known, eligible, rejected
messages), the forecast that was last published, and flags:

| Flag | Means | The fleet's P10 |
|---|---|---|
| `homes_missing` | fewer homes known than expected | unknown homes count as nothing |
| `fewer_eligible_than_in_training` | the share of eligible homes is below anything in training | lowered in proportion |
| `more_eligible_than_in_training` | it is above anything in training | held at the highest share a backtest has tested |
| `grid_event_open` | the batteries are at work | not revised until it is over |

Only the P10 is widened, and only downwards, because nobody sells the other side.

## The hard part: homes fail together

A warm evening empties many batteries at once, and an internet outage takes a district at a time. So the fleet's P10 cannot be
had by adding up the homes' or the districts' own P10s, and not by treating homes as independent either. The same chances for
the same 2,000 homes over 2,184 four-hour periods, added up in four ways:

| `services/forecast/check train` | P10 promised, share of rated power | Kept (should be 90 %) | From 18:00 to 22:00: promised | Kept |
|---|---:|---:|---:|---:|
| **joint scenarios** (shipped) | 81.4 % | **90.9 %** (89.1 to 92.6) | 73.5 % | **83.5 %** (76.9 to 89.6) |
| independent homes | 82.5 % | 83.2 % | 79.2 % | 57.7 % |
| sum of the districts' P10s | 80.4 % | 94.9 % | 72.7 % | 87.4 % |
| sum of the homes' P10s | 68.3 % | 35.0 % | 0.0 % | 100.0 % |

- **Independence** lets the homes' bad luck cancel out. In the evening, the period this exists for, it breaks four promises in ten.
- **Adding the districts' P10s** assumes that all districts have their bad day together. It is too careful, and leaves power unsold.
- **Adding the homes' P10s** is not even careful. One home is there or it is not, so its P10 is all or nothing: nothing in the evening,
  when no home is 90 % sure, and too much at the other hours, when the promise then breaks about four times in five.

The code that avoids this is `scenarios` in [`model.py`](src/forecast/model.py): one number per day that moves all homes, one per district
and day, and only then each home's own luck. That luck is a hash of the home's id and not a random generator with a state. So a home has the
same luck whoever else is in the fleet, which makes the result independent of the order of messages, and makes it impossible for
one more healthy home to lower a forecast.

**Is the model worth it?** Over the whole day its pinball loss is 0.375, against 0.428 for gradient boosting on the same inputs, 1.062 for the usual
value of the hour, 1.254 for last week and 8.566 for the nameplate, whose promise was never kept. **From 18:00 to 22:00 gradient
boosting is better, 1.227 against 1.328**, and it keeps about as many promises (84.6 %). It is not shipped because it gives one number for the fleet:
no districts, no joint scenarios, and no guarantee that a healthy home does not lower it.

### Nine in ten is an average

The 90.9 % above is made of errors that cancel. In three of the six periods 90 % lies outside the interval:

| Starts | Kept (should be 90 %) | 95 % interval | In ten histories with other seeds, mean | from, to |
|---|---:|---:|---:|---:|
| **18:00** | **83.5 %** | 76.9 to 89.6 | 89.0 % | 83.5 to 92.6 |
| 22:00 | 89.6 % | 85.7 to 93.1 | 90.3 % | 87.6 to 92.3 |
| **02:00** | **95.6 %** | 93.1 to 97.8 | 94.6 % | 93.4 to 95.6 |
| **06:00** | **95.3 %** | 92.9 to 97.5 | 93.8 % | 91.2 to 95.6 |
| 10:00 | 90.9 % | 87.1 to 94.2 | 91.8 % | 88.5 to 94.2 |
| 14:00 | 90.4 % | 86.8 to 93.4 | 92.1 % | 90.1 to 94.2 |

**From 02:00 to 10:00 the model is too careful.** All ten other histories say so as well, so it is the model and not the year. It leaves power
unsold then, and it hides the evening in the average. A test names these three periods, so none can join them unnoticed.

**In this year's evenings the promise was kept 83.5 % of the time.** In the ten histories the same model keeps between
83.5 and 92.6 % of its evening promises, 89.0 % on average. So this looks like a year with harder evenings than the one before it, and
not like a bias. A model that remembers one year will meet such years. The shape of the model was chosen while looking at this one
history, which makes the ten others the fairer test.

Everything else, hour by hour, is in the [model card](MODEL_CARD.md). **All of it is about an invented past.**

### What it says about the fleet of this repository

A run starts with every home healthy and 80 % charged at 18:00. For that fleet the P10 is 76.0 % of rated power with 50 homes and 78.2 % with
10,000. It also raises `more_eligible_than_in_training`: in 364 remembered
evenings something was always broken somewhere. The P10 is a little less than the 80 % that `scenario/island.toml` assumed as sold before there was a forecast, so the
award is a little smaller too. The first version of the synthetic past charged batteries to 100 % and
gave 31 %: a battery at 80 % in the evening was then nearly always that of a household that uses a lot. The scenario's batteries rest at 80 %, so now
the synthetic ones do too. No other assumption was changed after seeing a result.

## Run and test only this module

Needs [uv](https://docs.astral.sh/uv/), and Docker for the integration tests.

    services/forecast/check               # format, lint, types, unit and integration tests
    services/forecast/check unit
    services/forecast/check integration   # the real process against a real Kafka
    services/forecast/check train         # makes model/ and MODEL_CARD.md again

`BALLAST_PROJECT` and `BALLAST_PORTS` choose the stack, as for `./ballast`.

| Claim | Test |
|---|---|
| Order and duplicates of messages change nothing | `test_order_and_duplicates_change_nothing` (Hypothesis) |
| One more healthy home never lowers a quantile, also outside the training range | `test_one_more_healthy_home_never_lowers_a_quantile` (Hypothesis) |
| Quantiles never cross | `test_quantiles_never_cross_and_never_pass_what_is_there` (Hypothesis) |
| No method in the backtest sees the future | `test_forecasts_use_only_the_past` |
| The committed model and its scores are what the code makes; learned and judged again in half a minute | `test_the_committed_model_and_its_numbers_are_what_the_code_makes` |
| The model card is about the committed model | `test_the_model_card_is_about_the_committed_model` |
| Nine in ten is kept, except in the three periods named above | `test_quantiles_are_as_honest_as_the_readme_says` |
| Killed twelve times around the moment of publishing: each forecast is there once | `test_killed_at_any_moment_it_publishes_each_forecast_once` |
| Two instances at once: each forecast is there once | `test_two_instances_publish_once` |
| A restart repeats nothing; a message that cannot be read stops nothing | `test_revises_before_the_period_and_survives_nonsense` |

### Memory and time

The container is limited to 128 MiB. Measured on 2026-12-22 (arm64, Docker Desktop, 10,000 homes): 63 MiB twenty seconds after the first
forecast, 80 MiB at the peak, page cache included. On that busy laptop the first forecast was published 6 s after the process
started, waiting for the last home included. On a running stack:

    docker stats --no-stream ballast-forecast-1
    docker exec ballast-forecast-1 cat /sys/fs/cgroup/memory.peak
    ./ballast logs forecast

## What it deliberately does not do

- **Know the weather.** Nothing in the system reports it, so a heat wave is one of the 364 scenarios and not a warning.
- **Know real homes.** The past is invented, by [`synthetic.py`](training/synthetic.py), and the card lists every assumption.
- **Know why a battery is where it is.** It has learned that a home below its charge limit in the evening is usually one that uses a
  lot. Fifty homes that all stand at 77 % at 18:00, for whatever other reason, get a P10 of 26 % of their rated power instead of 76 %. That errs on the
  careful side, and it is a correlation, not a cause.
- **Learn while it runs.** A new model is a new file, a new backtest and a new version.
- **Choose what to bid.** It says what nine in ten looks like. How much of it to sell is the market's decision.
- **Replace a home that fails.** It counts homes that last the whole period. Dispatch moves shares, which can only help.
- **Load a pickle.** The model is whole numbers in JSON. A pickle runs code when it is opened, and a model is a file that gets passed around.
- **Keep rejected messages.** They are logged with topic, partition and offset, and counted; Kafka still has them, and the next report of that home replaces them.
