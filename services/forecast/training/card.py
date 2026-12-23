"""Writes the model card from the numbers of the backtest."""

from typing import Any

from training.backtest import SHIPPED, Score
from training.synthetic import PERIODS_PER_DAY

OTHER_WORLDS = 10
ADDED_UP = [SHIPPED, "independent homes", "sum of homes' quantiles", "sum of districts' quantiles"]


def table(head: str, rows: list[list[object]]) -> str:
    lines = [f"| {head} |", "|---" + "|---:" * head.count("|") + "|"]
    return "\n".join(lines + ["| " + " | ".join(map(str, row)) + " |" for row in rows])


def compared(scores: dict[str, Score]) -> str:
    head = "Method | Pinball loss | P10 promised | P10 kept | 95 % interval | Missing when broken | P50 kept | P90 kept"
    rows: list[list[object]] = [
        [
            f"**{name}** (shipped)" if name == SHIPPED else name,
            s["pinball"],
            f"{s['promised']} %",
            f"**{s['p10_kept']} %**",
            f"{s['p10_kept_low']} to {s['p10_kept_high']}",
            f"{s['missing_when_broken']} %",
            f"{s['p50_kept']} %",
            f"{s['p90_kept']} %",
        ]
        for name, s in scores.items()
    ]
    return table(head, rows)


def off_target(s: Score) -> str:
    """Whether the promises of the P10 were kept too rarely or too often to be chance, or "" if nine in ten is possible."""
    return "too few" if s["p10_kept_high"] < 90 else "too many" if s["p10_kept_low"] > 90 else ""


def errors(m: Any) -> str:
    """What the average hides."""
    by_hour = m["shipped_by_hour"].items()
    few, many = ([start for start, s in by_hour if off_target(s) == how] for how in ("too few", "too many"))
    return (
        f"The {m['all_day'][SHIPPED]['p10_kept']} % of the whole day is an average of errors that cancel. "
        f"90 % lies outside the interval in {len(few) + len(many)} of the {len(by_hour)} periods:\n"
        f"too few promises were kept at {' and '.join(few)}, too many at {' and '.join(many)}."
    )


def card(m: Any) -> str:
    """Written from the numbers, so that it cannot drift away from them."""
    hours: list[list[object]] = []
    for start, s in m["shipped_by_hour"].items():
        worlds = m["p10_kept_in_other_worlds"][start]
        low, high = m["eligible_share"][start]
        kept = [f"{s['p10_kept']} %", f"{s['p10_kept_low']} to {s['p10_kept_high']}"]
        others = [f"{sum(worlds) / len(worlds):.1f} %", f"{min(worlds)} to {max(worlds)}"]
        hours.append([start, f"{s['promised']} %", *kept, *others, f"{100 * low:.1f} to {100 * high:.1f} %"])
    fresh: list[list[object]] = [
        [f"{f['homes']:,}", *(f"{100 * f[q]:.1f} %" for q in ("p10", "p50", "p90"))] for f in m["fresh_fleet"]
    ]
    assumed: list[list[object]] = [
        [f"`{k}`", v if not isinstance(v, list) else f"once in {1 / v[0]:.0f} days, for {v[1]:g} hours on average"]
        for k, v in m["assumptions"].items()
    ]
    return f"""# Model card: {m["model_version"]}

Written by `./check train`. Do not edit: a test compares it with [`model/backtest.json`](model/backtest.json).

**All data is synthetic.** The island does not exist, so neither does its past. The numbers below say how well the model
knows an invented world, not how well it would do in a real one.

| | |
|---|---|
| Answers | how much of the fleet's rated power is still there at the end of the next four hours, for the fleet and per district |
| Needs | each home's last report, and the hour of the day. No weather forecast |
| Remembers | the last {m["days_remembered"]} days, each as one scenario for each of the six periods of the day |
| Kept as | whole numbers in JSON; the version is the SHA-256 of the file |
| Judged on | {m["forecasts_judged"]:,} forecasts for the {m["forecasts_judged"] // PERIODS_PER_DAY} days after those, learning again every four weeks |

## Against the baselines

Shares of the rated power of all homes. "Kept" means that at least the promised power was there: it should be 90, 50 and
10 %. Pinball loss is the average over the three quantiles, times 100; lower is better. The interval draws whole weeks
again (block bootstrap), because neighbouring days share their weather.

{compared({k: v for k, v in m["all_day"].items() if k not in ADDED_UP})}

Only the period from 18:00 to 22:00, the hardest one:

{compared({k: v for k, v in m["evening"].items() if k not in ADDED_UP})}

"Last period" and "last week" are the share that was kept then, plus the quantiles of the error this made during the past
year. "Usual for the hour" is the quantiles of the past year at the same hour. Gradient boosting (scikit-learn) sees the
hour, the share of eligible homes and the distribution of their charge, which is all the running service knows too.

## Three ways to add up homes

The same chances for the same homes, added up differently.

{compared({k: m["all_day"][k] for k in ADDED_UP})}

From 18:00 to 22:00:

{compared({k: m["evening"][k] for k in ADDED_UP})}

## Hour by hour

"Other worlds" repeats the backtest in {OTHER_WORLDS} histories with other seeds: it shows whether a row is off because of the
model or because of the weather of this one year.

{table("Starts | P10 promised | P10 kept | 95 % interval | Kept in other worlds, mean | from, to | Eligible homes seen", hours)}

{errors(m)}

## The fleet a run of this repository starts with

All homes healthy and 80 % charged at 18:00, as shares of their rated power:

{table("Homes | P10 | P50 | P90", fresh)}

## Limits

- The past was invented. A real fleet needs a real one, and this card again.
- No seasons, no weather forecast, no weekday: a weekend and a heat wave are in the scenarios, but nobody tells the model
  that one is coming.
- A year of evenings is {m["days_remembered"]} scenarios. The P10 is about the {round(m["days_remembered"] / 10)}th worst of them, and says little about the worst day in ten years.
- It does not know a home as an individual. A household that always empties its battery looks like any other with that charge.
- One scenario moves all homes by the same amount. Apart from outages, districts have no weather of their own.

## Assumptions of the synthetic past

Explained one by one in [`training/synthetic.py`](training/synthetic.py).

{table("Assumption | Value", assumed)}
"""
