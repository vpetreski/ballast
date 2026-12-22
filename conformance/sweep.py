#!/usr/bin/env python3
"""Where the thesis holds, and where it stops. Writes reports/sweep.json, which every published number about the physics comes from.

The island is run in Python (conformance/reference/island.py) for every combination of cloud delay, inertia and power sold. Then the
same three cases are run by the Rust simulator, once compiled for this machine and once as the WebAssembly that browsers load.
Needs Docker and Node: python3 -I conformance/sweep.py
"""

import copy
import datetime
import json
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "conformance/reference"))
import island  # noqa: E402

SOLD_MW = island.SCENARIO["homes"]["awarded_mw"]
ROUND_TRIP_S = island.SCENARIO["cloud_loop"]["round_trip_s"]
DELAYS_S = [i / 10 for i in range(31)]
INERTIAS_S = [i / 2 for i in range(2, 21)]
POWERS_MW = list(range(0, 51, 2))
UNTIL_S = 16.0  # the last relay opens long before this, on every island tried here

IN_NODE = """
import { readFileSync } from "node:fs";
const { default: init, Case, Island } = await import(`${process.argv[1]}/island_wasm.js`);
await init({ module_or_path: readFileSync(`${process.argv[1]}/island_wasm_bg.wasm`) });
const runs = {};
for (const name of ["A", "B", "C"]) {
  const one = new Island(Case[name]);
  one.step_to(150);
  runs[name] = { nadir_hz: one.nadir_hz, hz: Array.from(one.frequency_hz(0)) };
}
console.log(JSON.stringify(runs));
"""


def outcome(homes_mw: float, delay_s: float = 0.0, inertia_s: float | None = None, dt: float = 0.001, until_s: float = UNTIL_S) -> dict:
    scenario = copy.deepcopy(island.SCENARIO)
    scenario["grid"]["inertia_s"] = inertia_s or scenario["grid"]["inertia_s"]
    island.DT = dt
    run = island.simulate(homes_mw, delay_s, until_s, scenario)
    return {k: run[k] for k in ("nadir_hz", "nadir_after_trip_s", "first_cut_after_trip_s", "customers_cut")}


def cut(point: tuple[float, float, float]) -> float:
    return outcome(*point)["customers_cut"]


def run(*command: str) -> str:
    return subprocess.run(command, cwd=ROOT, check=True, capture_output=True, text=True).stdout


def rust() -> tuple[dict, dict]:
    """The three cases, compiled for this machine and for the browser."""
    with tempfile.TemporaryDirectory() as out:
        run("docker", "build", "--quiet", "-f", "services/edge/Dockerfile", "--target", "native", "--output", out, ".")
        native = json.loads((Path(out) / "native.json").read_text())
    module = ROOT / "services/control-room/vendor/island"
    return native, json.loads(run("node", "--input-type=module", "--eval", IN_NODE, "--", str(module)))


def furthest(native: dict, browser: dict) -> float:
    pairs = [(native[c]["nadir_hz"], browser[c]["nadir_hz"]) for c in native]
    for c in native:
        pairs += zip(native[c]["hz"], browser[c]["hz"], strict=True)
    return max(abs(a - b) for a, b in pairs)


def main() -> int:
    # What is measured must be what is committed, or the report would name the wrong commit.
    what = ("services/edge", "services/control-room/vendor", "scenario", "conformance/reference", "conformance/sweep.py")
    if run("git", "status", "--porcelain", "--", *what):
        sys.exit("commit your changes first")

    cases = {"A": outcome(0.0), "B": outcome(SOLD_MW), "C": outcome(SOLD_MW, ROUND_TRIP_S)}
    finer = {"A": outcome(0.0, dt=0.0005), "B": outcome(SOLD_MW, dt=0.0005), "C": outcome(SOLD_MW, ROUND_TRIP_S, dt=0.0005)}
    clouds = [(SOLD_MW, d, h) for h in INERTIAS_S for d in DELAYS_S]
    powers = [(float(p), d, None) for d in (0.0, ROUND_TRIP_S) for p in POWERS_MW]
    with ProcessPoolExecutor(4) as pool:
        cuts = list(pool.map(cut, clouds + powers, chunksize=16))
    by_cloud = [cuts[i : i + len(DELAYS_S)] for i in range(0, len(clouds), len(DELAYS_S))]
    local, remote = cuts[len(clouds) :][: len(POWERS_MW)], cuts[len(clouds) :][len(POWERS_MW) :]
    native, browser = rust()

    here = INERTIAS_S.index(island.SCENARIO["grid"]["inertia_s"])
    report = {
        "commit": run("git", "rev-parse", "HEAD").strip(),
        "date": datetime.date.today().isoformat(),
        "command": "python3 -I conformance/sweep.py",
        "cases": cases,
        "half_step_nadir_change_hz": round(max(abs(cases[c]["nadir_hz"] - finer[c]["nadir_hz"]) for c in cases), 6),
        "wasm_vs_native_max_hz": furthest(native, browser),
        "rust_vs_python_nadir_hz": round(max(abs(cases[c]["nadir_hz"] - native[c]["nadir_hz"]) for c in cases), 6),
        "customers_cut_by_cloud": {"round_trip_s": DELAYS_S, "inertia_s": INERTIAS_S, "sold_mw": SOLD_MW, "cut": by_cloud},
        "customers_cut_by_power": {"sold_mw": POWERS_MW, "local": local, "through_cloud": remote, "round_trip_s": ROUND_TRIP_S},
        # Where commanding the homes through the cloud is as good as letting them act: nobody is cut off.
        "cloud_wins_somewhere": any(c == 0 for row in by_cloud for c, d in zip(row, DELAYS_S, strict=True) if d >= 0.1),
        "slowest_cloud_that_cuts_nobody_s": max((d for d, c in zip(DELAYS_S, by_cloud[here], strict=True) if c == 0), default=None),
        "least_inertia_where_the_usual_cloud_cuts_nobody_s": min(
            (h for h, row in zip(INERTIAS_S, by_cloud, strict=True) if row[DELAYS_S.index(ROUND_TRIP_S)] == 0), default=None),
        "least_power_that_cuts_nobody_mw": min((p for p, c in zip(POWERS_MW, local, strict=True) if c == 0), default=None),
    }
    out = ROOT / "reports/sweep.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, separators=(",", ":")) + "\n")
    print(json.dumps({k: v for k, v in report.items() if not k.startswith("customers_cut")}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
