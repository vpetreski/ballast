// One run of the island, computed by the Rust physics, and how to read it at any moment.
import { Case, Island } from "../../vendor/island/island_wasm.js";

export const CASES = ["A", "B", "C"] as const;
export type CaseName = (typeof CASES)[number];

export interface Settings {
  roundTripS: number;
  inertiaS: number;
  homesMw: number;
}

/** Times in this page count from the trip: 0 is the moment the unit is lost. */
export const START_S = -0.5;
/** The latest cut within the range of the controls comes 8.2 s after the trip, on a heavy island that falls slowly. */
export const END_S = 9;

/** The first `count` samples are `1 / perSecond` apart; the first was taken at `firstAt`. */
export interface Run {
  firstAt: number;
  perSecond: number;
  hz: Float32Array;
  homesMw: Float32Array;
  cutMw: Float32Array;
}

export interface Moment {
  hz: number;
  homesMw: number;
  cutMw: number;
}

/** One step of the relays: from `at` on, `cutMw` of demand is off. */
export interface Cut {
  at: number;
  cutMw: number;
}

export interface Outcome {
  cutMw: number;
  lowestHz: number;
  lowestAt: number;
  highestHz: number;
  firstCutAt: number | null;
}

/** Needs the wasm module to be initialised. */
export function simulate(name: CaseName, settings: Settings, untilS = END_S): Run {
  // Freed by hand: `using` needs Symbol.dispose, which Safari on an iPhone does not have (26.2 has not).
  const island = new Island(Case[name], settings.homesMw, settings.inertiaS, settings.roundTripS);
  try {
    const perSecond = Island.samples_per_s();
    island.step_to(island.trip_at_s + untilS);
    return {
      firstAt: 1 / perSecond - island.trip_at_s,
      perSecond,
      hz: island.frequency_hz(0),
      homesMw: island.homes_mw(0),
      cutMw: island.cut_mw(0),
    };
  } finally {
    island.free();
  }
}

export type Runs = Record<CaseName, Run>;

export const simulateAll = (settings: Settings): Runs => ({
  A: simulate("A", settings),
  B: simulate("B", settings),
  C: simulate("C", settings),
});

/**
 * What was true at time `at`. Frequency and power are drawn as straight lines between samples. A cut is not: a relay
 * opens at once, so it counts only from the first sample that has it.
 */
export function momentAt(run: Run, at: number): Moment {
  const last = run.hz.length - 1;
  const place = Math.min(Math.max((at - run.firstAt) * run.perSecond, 0), last);
  // A sample's own time must find that sample, whatever the last bit of the division says.
  const before = Math.floor(place + 1e-6);
  const after = Math.min(before + 1, last);
  const part = Math.max(place - before, 0);
  const between = (samples: Float32Array) => {
    const from = samples[before] ?? 0;
    return from + ((samples[after] ?? from) - from) * part;
  };
  return { hz: between(run.hz), homesMw: between(run.homesMw), cutMw: run.cutMw[before] ?? 0 };
}

export function cutsOf(run: Run): Cut[] {
  const cuts: Cut[] = [];
  let seen = 0;
  for (const [n, cutMw] of run.cutMw.entries()) {
    if (cutMw > seen) cuts.push({ at: run.firstAt + n / run.perSecond, cutMw });
    seen = Math.max(seen, cutMw);
  }
  return cuts;
}

export function outcomeOf(run: Run): Outcome {
  let low = 0;
  let highestHz = 0;
  for (const [n, hz] of run.hz.entries()) {
    if (hz < (run.hz[low] ?? 0)) low = n;
    highestHz = Math.max(highestHz, hz);
  }
  return {
    cutMw: run.cutMw.at(-1) ?? 0,
    lowestHz: run.hz[low] ?? 0,
    lowestAt: run.firstAt + low / run.perSecond,
    highestHz,
    firstCutAt: cutsOf(run)[0]?.at ?? null,
  };
}
