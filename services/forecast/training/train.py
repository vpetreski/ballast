"""Makes everything in model/ and MODEL_CARD.md from the fixed seed.

python -m training.train
"""

import json
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

import numpy as np

from forecast.model import Fleet, Floats, Model, Period, careful, quantiles, scenarios
from training.backtest import SHIPPED, Backtest, hour, run, score
from training.card import OTHER_WORLDS, card
from training.fit import FULL_KWH, STEP_KWH, WINDOW, device_keys, fit
from training.synthetic import HOMES, PERIODS_PER_DAY, Assumptions, History, simulate

HERE = Path(__file__).parents[1]
MODEL, METRICS, CARD = HERE / "model/model.json", HERE / "model/backtest.json", HERE / "MODEL_CARD.md"


def milli(values: Floats) -> Any:
    return np.rint(values * 1000).astype(int).tolist()


def as_json(periods: tuple[Period, ...], districts: int) -> str:
    """One line per period of the day. In whole numbers: the same training gives the same bytes and the same version."""
    lines = [
        json.dumps(
            {
                "starts_at": hour(n),
                "eligible_share_milli": milli(np.array(p.eligible_share)),
                "highest_promise_milli": int(p.highest_promise * 1000),
                "usual_milli": milli(p.usual),
                "day_milli": milli(p.day),
                "reached_milli": milli(p.reached),
            },
            separators=(",", ":"),
        )
        for n, p in enumerate(periods)
    ]
    names = json.dumps([f"district-{d:02d}" for d in range(districts)])
    return (
        f'{{"trained_on":"synthetic data",\n"step_kwh":{STEP_KWH},\n"districts":{names},\n"periods":[\n'
        + ",\n".join(lines)
        + "\n]}\n"
    )


def model(history: History, backtest: Backtest) -> str:
    """The file that ships: learned from the whole past, with the highest promise that the backtest ever made."""
    learned = fit(history, history.periods)
    periods = tuple(replace(p, highest_promise=highest_promise(backtest, n)) for n, p in enumerate(learned))
    return as_json(periods, HOMES["districts"])


def highest_promise(b: Backtest, of_day: int) -> float:
    return float(b.forecasts[SHIPPED][b.periods % PERIODS_PER_DAY == of_day, 0].max())


def fresh_fleet(model: Model, homes: int) -> dict[str, float]:
    """The fleet every run of this repository starts with: all homes healthy and 80 percent charged, at 18:00."""
    districts, rated = HOMES["districts"], HOMES["rated_power_w"]
    spare = FULL_KWH
    fleet = Fleet(
        districts=model.districts,
        remembered_as=tuple(range(districts)),
        key=device_keys(homes),
        district=np.arange(1, homes + 1) % districts,
        rated_w=np.full(homes, rated, np.int64),
        spare_kwh=np.full(homes, spare),
        known_w=homes * rated,
    )
    q = careful(quantiles(scenarios(model.periods[0], model.step_kwh, fleet).sum(axis=1)), model.periods[0], fleet)
    return {
        "homes": homes,
        "p10": q.p10_w / fleet.known_w,
        "p50": q.p50_w / fleet.known_w,
        "p90": q.p90_w / fleet.known_w,
    }


def main() -> None:
    history = simulate(Assumptions())
    backtest = run(history)
    MODEL.write_text(model(history, backtest))
    shipped = Model.load(MODEL)

    worlds = [run(simulate(Assumptions(seed=seed)), only_shipped=True) for seed in range(1, OTHER_WORLDS + 1)]
    metrics = {
        "model_version": shipped.version,
        "days_remembered": WINDOW,
        "forecasts_judged": len(backtest.kept),
        "all_day": {name: score(backtest, name) for name in backtest.forecasts},
        "evening": {name: score(backtest, name, 0) for name in backtest.forecasts},
        "shipped_by_hour": {hour(n): score(backtest, SHIPPED, n) for n in range(PERIODS_PER_DAY)},
        "p10_kept_in_other_worlds": {
            hour(n): [score(w, SHIPPED, n)["p10_kept"] for w in worlds] for n in range(PERIODS_PER_DAY)
        },
        "fresh_fleet": [fresh_fleet(shipped, homes) for homes in (50, 2000, 10_000)],
        "eligible_share": {hour(n): list(p.eligible_share) for n, p in enumerate(shipped.periods)},
        "assumptions": asdict(Assumptions()),
    }
    METRICS.write_text(json.dumps(metrics, indent=1) + "\n")
    CARD.write_text(card(json.loads(METRICS.read_text())))
    print(CARD.read_text())


if __name__ == "__main__":
    main()
