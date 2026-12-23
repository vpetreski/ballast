import { availableParallelism } from "node:os";
import { Worker } from "node:worker_threads";
import { expect, test } from "vitest";
import { positions } from "../../src/physics/sweep.ts";
import { KNOBS } from "../../src/stage/Controls.tsx";
import type { Places } from "./map.worker.ts";

const work = (places: Places) =>
  new Promise<{ compared: number; wrong: string[] }>((done, failed) =>
    new Worker(new URL("./map.worker.ts", import.meta.url), { workerData: places })
      .once("message", done)
      .once("error", failed),
  );

test("the sentence under the map agrees with island C, wherever the three sliders stand", async () => {
  const [roundTripS, inertiaS, homesMw] = KNOBS.map(positions) as [number[], number[], number[]];
  const count = Math.ceil(availableParallelism() / 2);
  // Dealt out like cards, because the work is not the same for every power.
  const hands = Array.from({ length: count }, (_, n) => homesMw.filter((_, m) => m % count === n));
  const parts = await Promise.all(hands.map((homesMw) => work({ homesMw, inertiaS, roundTripS })));
  expect(parts.flatMap(({ wrong }) => wrong).slice(0, 5)).toEqual([]);
  expect(parts.reduce((all, { compared }) => all + compared, 0)).toBe(61 * 91 * 51);
}, 600_000);
