"""Where the limits of a change come from: `python -m evaluation.limits` asks the reference model for other curves."""

import copy
import sys
from itertools import pairwise
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parents[3] / "conformance/reference"))
import island  # type: ignore[import-not-found]

BLOCK_MW = 40.0


def run(deadband_mhz: int, full_at_mhz: int, delay_s: float) -> dict[str, Any]:
    scenario = copy.deepcopy(island.SCENARIO)
    scenario["droop"] |= {"deadband_hz": deadband_mhz / 1000, "full_at_hz": full_at_mhz / 1000}
    result: dict[str, Any] = island.simulate(BLOCK_MW, delay_s, sc=scenario)
    power = [homes_mw for _, _, homes_mw, _ in result["trace"]][:600]  # a minute
    slopes = [b - a for a, b in pairwise(power) if abs(b - a) > 1e-3]
    return {
        "nadir_hz": result["nadir_hz"],
        "homes_mj": round(result["homes_energy_mj"]),
        "turns": sum(a * b < 0 for a, b in pairwise(slopes)),
    }


def main() -> None:
    print("| deadband mHz | full power mHz | delay s | lowest Hz | homes give MJ | turns of power in a minute |")
    print("|---:|---:|---:|---:|---:|---:|")
    curves = [(15, full) for full in (100, 200, 300, 400, 500, 600, 800)] + [(d, 500) for d in (10, 30, 50)]
    for deadband, full_at in curves:
        r = run(deadband, full_at, 0.0)
        print(f"| {deadband} | {full_at} | 0 | {r['nadir_hz']:.3f} | {r['homes_mj']:,} | {r['turns']} |")
    for full_at in (400, 500, 600):
        r = run(15, full_at, 1.5)
        print(f"| 15 | {full_at} | 1.5 | {r['nadir_hz']:.3f} | {r['homes_mj']:,} | {r['turns']} |")


if __name__ == "__main__":
    main()
