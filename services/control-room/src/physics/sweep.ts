// The map: how much demand is cut on island C for every pair of cloud round trip and inertia.
import { outcomeOf, type Settings, simulate } from "./run.ts";

export const COLUMNS = 61;
export const ROWS = 46;
export const ROUND_TRIP = { min: 0, max: 3 } as const;
export const INERTIA = { min: 1, max: 10 } as const;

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

/** The longest round trip up to which no light goes out at this inertia; null if even the shortest is too long. */
export function longestGoodRoundTrip(cells: Cells, row: number): number | null {
  const line = cells.subarray(row * COLUMNS, (row + 1) * COLUMNS);
  const firstBad = line.findIndex((cutMw) => cutMw > 0);
  if (firstBad === 0) return null;
  return roundTripOf(firstBad === -1 ? COLUMNS - 1 : firstBad - 1);
}

/** The lowest inertia from which on the cloud is good enough at every round trip on the map. */
export function inertiaWhereCloudAlwaysWorks(cells: Cells): number | null {
  let from: number | null = null;
  for (let row = ROWS - 1; row >= 0; row--) {
    if (longestGoodRoundTrip(cells, row) !== ROUND_TRIP.max) break;
    from = inertiaOf(row);
  }
  return from;
}

export const rowOf = (inertiaS: number): number =>
  Math.round(((inertiaS - INERTIA.min) / (INERTIA.max - INERTIA.min)) * (ROWS - 1));

export interface Question {
  homesMw: number;
}

export interface Answer {
  homesMw: number;
  cells: Cells;
  /** False while the map is still becoming finer. */
  exact: boolean;
}
