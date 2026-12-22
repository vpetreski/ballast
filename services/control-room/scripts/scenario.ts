// Copies the numbers this page needs from scenario/island.toml, so that the page can be built without the repository around it.
// A unit test fails when the copy is out of date.
import { readFileSync, writeFileSync } from "node:fs";
import { parse } from "smol-toml";

type Table = Record<string, Record<string, number>>;

const root = new URL("../../../", import.meta.url);

export function scenario() {
  const { grid, trip, shedding, homes, droop, cloud_loop } = parse(
    readFileSync(new URL("scenario/island.toml", root), "utf8"),
  ) as unknown as Table & { shedding: { stages_hz: number[] } };
  const pick = (table: Record<string, number> | undefined, key: string) => {
    const value = table?.[key];
    if (typeof value !== "number") throw new Error(`scenario/island.toml has no number ${key}`);
    return value;
  };
  return {
    nominalHz: pick(grid, "nominal_hz"),
    demandMw: pick(grid, "demand_mw"),
    inertiaS: pick(grid, "inertia_s"),
    lostMw: pick(trip, "lost_mw"),
    firstCutHz: shedding.stages_hz[0] ?? 0,
    homes: pick(homes, "count"),
    ratedPowerW: pick(homes, "rated_power_w"),
    awardedMw: pick(homes, "awarded_mw"),
    measurementDelayS: pick(droop, "measurement_delay_s"),
    roundTripS: pick(cloud_loop, "round_trip_s"),
  };
}

if (import.meta.main) {
  writeFileSync(new URL("../src/scenario.json", import.meta.url), `${JSON.stringify(scenario(), null, 2)}\n`);
}
