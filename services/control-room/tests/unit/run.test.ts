import "./physics.ts";
import { readFileSync } from "node:fs";
import * as fc from "fast-check";
import { describe, expect, test } from "vitest";
import {
  CASES,
  type CaseName,
  cutsOf,
  END_S,
  momentAt,
  outcomeOf,
  START_S,
  simulate,
} from "../../src/physics/run.ts";
import { USUAL } from "../../src/stage/Controls.tsx";

interface Vector {
  nadir_hz: number;
  first_cut_after_trip_s: number | null;
  customers_cut: number;
  trace: [at_s: number, hz: number, homes_mw: number, cut_mw: number][];
}
const vectors = JSON.parse(
  readFileSync(new URL("../../../../conformance/vectors/trip.json", import.meta.url), "utf8"),
) as Record<CaseName, Vector>;
const TRIP_AT_S = 5;

const settings = fc.record({
  roundTripS: fc.double({ min: 0, max: 3, noNaN: true }),
  inertiaS: fc.double({ min: 1, max: 10, noNaN: true }),
  homesMw: fc.integer({ min: 0, max: 50 }),
});
const moment = fc.double({ min: START_S, max: END_S, noNaN: true });

describe.each(CASES)("case %s against the Python reference", (name) => {
  const { trace, nadir_hz, customers_cut, first_cut_after_trip_s } = vectors[name];

  test("150 seconds agree within 2 mHz and 0.2 MW, the distance services/edge allows itself", () => {
    const run = simulate(name, USUAL, 145);
    for (const [at_s, hz, homes_mw, cut_mw] of trace) {
      const now = momentAt(run, at_s - TRIP_AT_S);
      expect(Math.abs(now.hz - hz), `frequency at ${at_s} s`).toBeLessThan(0.002);
      expect(Math.abs(now.homesMw - homes_mw), `homes at ${at_s} s`).toBeLessThan(0.2);
      expect(now.cutMw, `cut at ${at_s} s`).toBeCloseTo(cut_mw, 3);
    }
  });

  test("the outcome the page prints is the outcome of the reference", () => {
    const outcome = outcomeOf(simulate(name, USUAL));
    expect(outcome.cutMw / 400).toBeCloseTo(customers_cut, 6);
    expect(Math.abs(outcome.lowestHz - nadir_hz)).toBeLessThan(0.002);
    if (first_cut_after_trip_s === null) expect(outcome.firstCutAt).toBeNull();
    // Seen at the first sample after it happened, and there are fifty samples per second.
    else expect((outcome.firstCutAt ?? 0) - first_cut_after_trip_s).toBeLessThanOrEqual(0.021);
  });
});

test("a moment lies between its two samples, and a cut never comes early", async () => {
  const run = simulate("C", USUAL);
  await fc.assert(
    fc.property(moment, (at) => {
      const place = (at - run.firstAt) * run.perSecond;
      const [a, b] = [run.hz[Math.floor(place + 1e-6)] ?? 0, run.hz[Math.ceil(place)] ?? 0];
      const now = momentAt(run, at);
      expect(now.hz).toBeGreaterThanOrEqual(Math.min(a, b) - 1e-9);
      expect(now.hz).toBeLessThanOrEqual(Math.max(a, b) + 1e-9);
      const known = cutsOf(run).filter((cut) => cut.at <= at + 1e-6);
      expect(now.cutMw).toBe(known.at(-1)?.cutMw ?? 0);
    }),
  );
});

test("scrubbing back and forth shows the same moment as playing", async () => {
  const run = simulate("A", USUAL);
  await fc.assert(
    fc.property(fc.array(moment, { minLength: 1 }), moment, (wandering, at) => {
      const direct = momentAt(run, at);
      for (const stop of wandering) momentAt(run, stop);
      expect(momentAt(run, at)).toEqual(direct);
    }),
  );
});

test("whatever the controls say, no more is cut after the page stops looking", async () => {
  await fc.assert(
    fc.property(settings, fc.constantFrom(...CASES), (chosen, name) => {
      expect(outcomeOf(simulate(name, chosen)).cutMw).toBe(outcomeOf(simulate(name, chosen, 60)).cutMw);
    }),
    {
      numRuns: 400,
      // The latest cuts that a search over the steps of the controls found.
      examples: [
        [{ homesMw: 12, inertiaS: 10, roundTripS: 0.1 }, "C"],
        [{ homesMw: 13, inertiaS: 9.7, roundTripS: 0.4 }, "C"],
        [{ homesMw: 12, inertiaS: 9.75, roundTripS: 1.5 }, "B"],
        [{ homesMw: 14, inertiaS: 8.788524717721726, roundTripS: 0 }, "B"],
      ],
    },
  );
});

test("cuts only ever add up, and are whole stages of the scenario", async () => {
  await fc.assert(
    fc.property(settings, (chosen) => {
      const cuts = cutsOf(simulate("C", chosen)).map((cut) => cut.cutMw);
      expect(cuts).toEqual(cuts.toSorted((a, b) => a - b));
      for (const mw of cuts)
        expect((mw / 400) * 1000).toBeCloseTo(Math.round(((mw / 400) * 1000) / 25) * 25, 3);
    }),
  );
});
