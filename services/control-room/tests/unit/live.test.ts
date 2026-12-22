import * as fc from "fast-check";
import { expect, test } from "vitest";
import { deliveries, gridEvents, picture, proposals } from "../../src/live/shapes.ts";
import { extend, type History, interrupt, WINDOW_US } from "../../src/live/stream.ts";
import { clock, energy, money, power } from "../../src/live/units.ts";

const at = (at_us: number) => ({ at_us, frequency_uhz: 50_000_000 });

test("in any order and with any holes, the history stays in order, inside its window, and ends with the newest", async () => {
  await fc.assert(
    fc.property(fc.array(fc.option(fc.integer({ min: 0, max: 3 * WINDOW_US }), { freq: 5 })), (stream) => {
      const history = stream.reduce<History>((h, us) => (us === null ? interrupt(h) : extend(h, at(us))), []);
      const times = history.flatMap((p) => (p === null ? [] : [p.at_us]));
      expect(times).toEqual([...new Set(times)].sort((a, b) => a - b));
      const newest = times.at(-1) ?? 0;
      expect(times.every((us) => us >= newest - WINDOW_US)).toBe(true);
      expect(history.some((p, n) => p === null && history[n + 1] === null)).toBe(false);
    }),
  );
});

test("a repeated or late picture changes nothing; a clock that starts again starts a new line", () => {
  const history = extend(extend([], at(100_000_000)), at(100_100_000));
  expect(extend(history, at(100_100_000))).toBe(history);
  expect(extend(history, at(99_000_000))).toBe(history);
  expect(extend(history, at(0))).toEqual([at(0)]);
});

test("integers may come as numbers or as text, and nothing else passes", () => {
  expect(picture.parse({ at_us: "5", frequency_uhz: 49_990_000, event: null })).toEqual({
    at_us: 5,
    frequency_uhz: 49_990_000,
  });
  for (const bad of [{}, { at_us: 1.5, frequency_uhz: 1 }, { at_us: "x", frequency_uhz: 1 }, null]) {
    expect(picture.safeParse(bad).success).toBe(false);
  }
});

test("long and short names of a verdict are the same", () => {
  const body = (verdict: string) => ({
    settled: true,
    deliveries: [{ device_id: "home-00001", verdict, evidence_j: 1, metered_j: 1, accepted_j: 1 }],
  });
  expect(deliveries.parse(body("DELIVERY_VERDICT_SHORT"))).toEqual(deliveries.parse(body("SHORT")));
});

test("an open event has no end yet, and a short proposal is still a proposal", () => {
  const event = {
    event_id: "e",
    opened_at_us: 1,
    closed_at_us: null,
    nadir_uhz: 1,
    nadir_at_us: 1,
    phase: "OPENED",
  };
  expect(gridEvents.parse([event])[0]?.closed_at_us).toBeNull();
  const short = { proposal_id: "p", event_id: "e", findings: [{ text: "It fell." }] };
  expect(proposals.parse([short])[0]?.findings).toEqual([{ text: "It fell.", citations: [] }]);
});

test("units", () => {
  expect([power(40_000_000), power(200_000), power(12)]).toEqual(["40 MW", "200 kW", "12 W"]);
  expect([energy(5_700_000_000), energy(5_700_000), energy(114_739)]).toEqual([
    "1.58 MWh",
    "1.58 kWh",
    "114.7 kJ",
  ]);
  expect([money(177_946, "ISL"), money(-5, "ISL")]).toEqual(["0.177946 ISL", "−0.000005 ISL"]);
  expect(clock(3_725_900_000)).toBe("01:02:05");
});
