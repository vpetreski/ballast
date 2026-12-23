// The map: how much demand is cut on island C for every pair of cloud round trip and inertia. And its answers in numbers, which
// are not read from the map but computed for the exact place of the sliders, so they agree with island C above.
import { outcomeOf, type Settings, simulate } from "./run.ts";

export const COLUMNS = 61;
export const ROWS = 46;
export const ROUND_TRIP = { min: 0, max: 3, step: 0.05 } as const;
export const INERTIA = { min: 1, max: 10, step: 0.1 } as const;

export const roundTripOf = (column: number): number => (column * ROUND_TRIP.max) / (COLUMNS - 1);
export const inertiaOf = (row: number): number =>
  INERTIA.min + (row * (INERTIA.max - INERTIA.min)) / (ROWS - 1);

/** Demand cut in MW, row by row, the lowest inertia first. */
export type Cells = Float32Array;

export interface Block {
  column: number;
  row: number;
  /** Until its neighbours are computed, a cell stands for a square of this size. */
  size: number;
}

/** Coarse first, then finer: the shape is there at once and becomes exact. Every cell comes exactly once. */
export function* order(): Generator<Block> {
  const coarsest = 8;
  for (let size = coarsest; size >= 1; size /= 2) {
    for (let row = 0; row < ROWS; row += size) {
      for (let column = 0; column < COLUMNS; column += size) {
        const known = size < coarsest && row % (size * 2) === 0 && column % (size * 2) === 0;
        if (!known) yield { column, row, size };
      }
    }
  }
}

export function fill(cells: Cells, { column, row, size }: Block, cutMw: number) {
  for (let r = row; r < Math.min(row + size, ROWS); r++) {
    cells.fill(cutMw, r * COLUMNS + column, r * COLUMNS + Math.min(column + size, COLUMNS));
  }
}

export const cutThroughCloud = (settings: Settings): number => outcomeOf(simulate("C", settings)).cutMw;

/** Every place where a slider can stand, as the slider itself writes it. */
export const positions = ({ min, max, step }: { min: number; max: number; step: number }): number[] =>
  Array.from({ length: Math.round((max - min) / step) + 1 }, (_, n) => Number((min + n * step).toFixed(2)));

/**
 * The first place from which on something holds, or undefined. It halves the range seven times instead of trying every place,
 * because a longer round trip never saves a light that a shorter one loses, and more inertia never loses one.
 */
function firstWhere(places: number[], holds: (place: number) => boolean): number | undefined {
  let [from, to] = [0, places.length];
  while (from < to) {
    const middle = (from + to) >> 1;
    if (holds(places[middle] as number)) to = middle;
    else from = middle + 1;
  }
  return places[from];
}

/** The longest round trip up to which no light goes out; null if even the shortest is too long. */
export function longestGoodRoundTrip(homesMw: number, inertiaS: number): number | null {
  const places = positions(ROUND_TRIP);
  const tooLong = firstWhere(places, (roundTripS) => cutThroughCloud({ homesMw, inertiaS, roundTripS }) > 0);
  return (tooLong === undefined ? places.at(-1) : places[places.indexOf(tooLong) - 1]) ?? null;
}

/** The lowest inertia from which on the cloud is good enough at every round trip on the map. */
export const inertiaWhereCloudAlwaysWorks = (homesMw: number): number | null =>
  firstWhere(
    positions(INERTIA),
    (inertiaS) => cutThroughCloud({ homesMw, inertiaS, roundTripS: ROUND_TRIP.max }) === 0,
  ) ?? null;

export interface Question {
  homesMw: number;
}

export interface Answer {
  homesMw: number;
  cells: Cells;
  /** False while the map is still becoming finer. */
  exact: boolean;
}
