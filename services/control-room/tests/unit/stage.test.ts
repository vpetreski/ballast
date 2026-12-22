import * as fc from "fast-check";
import { expect, test } from "vitest";
import { COLUMNS, fill, longestGoodRoundTrip, order, ROWS } from "../../src/physics/sweep.ts";
import { ASPECT, LIGHTS, LIGHTS_PER_FEEDER, lights, lightsOut } from "../../src/stage/island.ts";
import { darkness, progress } from "../../src/stage/lights.ts";
import { advance, Player } from "../../src/stage/player.ts";

const all = lights();

test("there are exactly ten thousand lights, each with its own place in the order of cutting", () => {
  expect(all).toHaveLength(LIGHTS);
  expect(new Set(all.map((l) => l.rank)).size).toBe(LIGHTS);
  expect(Math.max(...all.map((l) => l.rank))).toBe(LIGHTS - 1);
  for (const { x, y } of all) {
    expect(Math.min(x, y)).toBeGreaterThan(0);
    expect(Math.max(x, y)).toBeLessThan(1);
  }
  expect(ASPECT).toBeGreaterThan(1);
});

test("the island is the same on every visit", () => expect(lights()).toEqual(all));

test("every relay stage puts out its exact share of the lights, in whole neighbourhoods", () => {
  for (const share of [0.05, 0.1, 0.2, 0.275, 0.35, 0.425, 0.5, 0.55, 0.6]) {
    const out = lightsOut(share * 400, 400);
    expect(out).toBe(Math.round(share * LIGHTS));
    expect(all.filter((l) => l.rank < out)).toHaveLength(out);
    expect(out % LIGHTS_PER_FEEDER).toBe(0);
  }
});

test("what is dark stays dark: a later cut contains the earlier one", () => {
  const cuts = [
    { at: 1.32, cutMw: 20 },
    { at: 1.52, cutMw: 40 },
    { at: 1.72, cutMw: 80 },
  ];
  expect(darkness(cuts, 400)).toEqual([
    { at: 1.32, below: 500 },
    { at: 1.52, below: 1000 },
    { at: 1.72, below: 2000 },
  ]);
});

test("a frame is drawn again only while a light is going out", () => {
  const dark = darkness([{ at: 1.32, cutMw: 20 }], 400);
  const at = (time: number) => progress({ time, islands: [{ box: {} as DOMRect, dark }] });
  expect(at(0)).toBe(at(1.31));
  expect(at(1.32)).not.toBe(at(1.31));
  expect(at(1.36)).not.toBe(at(1.34));
  expect(at(2)).toBe(at(7));
});

test("playing never leaves the track, never goes back and never jumps", async () => {
  const track = { start: -0.5, end: 7 };
  await fc.assert(
    fc.property(
      fc.double({ min: -0.5, max: 7, noNaN: true }),
      fc.double({ min: -50, max: 1e7, noNaN: true }),
      fc.constantFrom(1, 1 / 5, 1 / 20),
      (time, elapsed, speed) => {
        const next = advance(time, elapsed, speed, track);
        expect(next).toBeGreaterThanOrEqual(time);
        expect(next).toBeLessThanOrEqual(Math.min(track.end, time + 0.5 * speed + 1e-9));
      },
    ),
  );
});

test("the player remembers how far the visitor has seen, until a reset", async () => {
  await fc.assert(
    fc.property(fc.array(fc.double({ min: -9, max: 99, noNaN: true }), { minLength: 1 }), (stops) => {
      const player = new Player({ start: -0.5, end: 7 }, 1);
      let furthest = player.time;
      for (const stop of stops) {
        player.seek(stop);
        expect(player.time).toBe(Math.min(Math.max(stop, -0.5), 7));
        furthest = Math.max(furthest, player.time);
        expect(player.seen).toBe(furthest);
      }
    }),
  );
});

test("the map computes every cell exactly once, and is full from the first pass on", () => {
  const cells = new Float32Array(ROWS * COLUMNS).fill(-1);
  const seen = new Set<number>();
  for (const block of order()) {
    const key = block.row * COLUMNS + block.column;
    expect(seen.has(key)).toBe(false);
    if (block.size < 8) expect(cells.includes(-1)).toBe(false);
    seen.add(key);
    fill(cells, block, key);
  }
  expect(seen.size).toBe(ROWS * COLUMNS);
  expect([...cells]).toEqual(Array.from(cells.keys()));
});

test("the longest good round trip ends before the first cell with a cut", () => {
  const cells = new Float32Array(ROWS * COLUMNS);
  expect(longestGoodRoundTrip(cells, 3)).toBe(3);
  cells[3 * COLUMNS + 14] = 20;
  expect(longestGoodRoundTrip(cells, 3)).toBeCloseTo(0.65);
  cells[3 * COLUMNS] = 20;
  expect(longestGoodRoundTrip(cells, 3)).toBeNull();
});
