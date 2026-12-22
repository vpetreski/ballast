"""Reference model of the island, in plain Python with no dependencies.

It exists to disagree with the Rust simulator. Both read scenario/island.toml, neither shares code with the other, and
conformance/vectors/ holds what this one says. Run it to print the three cases, or with --write to refresh the vectors.
"""

import hashlib
import json
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCENARIO = tomllib.loads((ROOT / "scenario/island.toml").read_text())
DT = 0.001


def droop_w(frequency_uhz: int, nominal: int, deadband: int, full_at: int, limit_w: int) -> int:
    """What one battery owes at this frequency. Integers only; rounds down."""
    below = min(max(nominal - deadband - frequency_uhz, 0), full_at - deadband)
    return limit_w * below // (full_at - deadband)


def event_id(grid: str, opened_at_us: int) -> str:
    """The same trip always gets the same id, whoever computes it and however often."""
    return hashlib.sha256(f"{grid}|{opened_at_us // 1_000_000}".encode()).hexdigest()[:16]


def manifest_sha256(accepted_j: dict[str, int]) -> str:
    lines = sorted(f"{device}:{joules}\n" for device, joules in accepted_j.items())
    return hashlib.sha256("".join(lines).encode()).hexdigest()


def simulate(homes_mw: float, extra_delay_s: float = 0.0, seconds: float = 150.0, sc: dict = SCENARIO) -> dict:
    grid, trip, gov, shed = sc["grid"], sc["trip"], sc["governor"], sc["shedding"]
    droop, rec = sc["droop"], sc["recovery"]
    f0, demand = grid["nominal_hz"], grid["demand_mw"]
    slots = max(1, round((droop["measurement_delay_s"] + extra_delay_s) / DT))
    past = [0.0] * slots
    df = plant = battery = cut = energy = 0.0
    stage, waiting, first_cut, nadir, nadir_at = 0, None, None, 0.0, 0.0
    trace = []
    for i in range(round(seconds / DT)):
        t = i * DT
        since_trip = t - trip["at_s"]
        lost = trip["lost_mw"] if since_trip >= 0 else 0.0
        spare = trip["lost_mw"] * min(max((since_trip - rec["start_s"]) / rec["ramp_s"], 0.0), 1.0)
        measured, past[i % slots] = past[i % slots], df
        share = max(0.0, -measured - droop["deadband_hz"]) / (droop["full_at_hz"] - droop["deadband_hz"])
        battery += DT * (homes_mw * min(1.0, share) - battery) / droop["inverter_lag_s"]
        want = -df / f0 / gov["droop"] * gov["rating_mw"]
        plant += DT * (min(gov["headroom_mw"], max(-gov["footroom_mw"], want)) - plant) / gov["time_constant_s"]
        if stage < len(shed["stages_hz"]) and f0 + df <= shed["stages_hz"][stage]:
            waiting = t if waiting is None else waiting
            if t - waiting >= shed["relay_delay_s"] - 1e-9:
                cut += shed["stage_share"][stage] * demand
                first_cut = t if first_cut is None else first_cut
                stage, waiting = stage + 1, None
        else:
            waiting = None
        balance = -lost + spare + plant + battery + cut - grid["load_damping_per_hz"] * demand * df
        df += DT * balance / demand * f0 / (2 * grid["inertia_s"])
        energy += battery * DT
        if df < nadir:
            nadir, nadir_at = df, t + DT
        if (i + 1) % 100 == 0:
            trace.append([round(t + DT, 3), round(f0 + df, 6), round(battery, 4), round(cut, 4)])
    return {
        "nadir_hz": round(f0 + nadir, 6),
        "nadir_after_trip_s": round(nadir_at - trip["at_s"], 3),
        "first_cut_after_trip_s": None if first_cut is None else round(first_cut - trip["at_s"], 3),
        "customers_cut": round(cut / demand, 6),
        "homes_energy_mj": round(energy, 4),
        "end_hz": round(f0 + df, 6),
        "trace": trace,
    }


def cases() -> dict:
    sold = SCENARIO["homes"]["awarded_mw"]
    return {
        "A": simulate(0.0),
        "B": simulate(sold),
        "C": simulate(sold, SCENARIO["cloud_loop"]["round_trip_s"]),
    }


def vectors() -> dict:
    droop_cases = [
        {"frequency_uhz": f, "power_w": droop_w(f, 50_000_000, 15_000, 500_000, 4000)}
        for f in (51_000_000, 50_000_000, 49_985_000, 49_984_999, 49_900_000, 49_742_500, 49_500_001, 49_500_000, 47_000_000)
    ]
    books = {"home-00002": 7, "home-00001": 1_250_000, "home-00010": 0}
    return {
        "droop": {"nominal_uhz": 50_000_000, "deadband_uhz": 15_000, "full_at_uhz": 500_000, "power_limit_w": 4000, "cases": droop_cases},
        "event_id": {"cases": [{"grid": "island", "opened_at_us": t, "event_id": event_id("island", t)} for t in (0, 5_999_999, 6_000_000, 2_592_005_250_000)]},
        "manifest": {"accepted_j": books, "sha256": manifest_sha256(books)},
        "trip": cases(),
    }


if __name__ == "__main__":
    out = ROOT / "conformance/vectors"
    if "--write" in sys.argv:
        out.mkdir(exist_ok=True)
        for name, body in vectors().items():
            (out / f"{name}.json").write_text(json.dumps(body, separators=(",", ":") if name == "trip" else None, indent=None if name == "trip" else 2) + "\n")
    for name, r in cases().items():
        print(name, {k: v for k, v in r.items() if k != "trace"})
