import init from "../../vendor/island/island_wasm.js";
import {
  type Answer,
  COLUMNS,
  cutThroughCloud,
  fill,
  inertiaOf,
  order,
  type Question,
  ROWS,
  roundTripOf,
} from "./sweep.ts";

const ready = init();
let newest = 0;

/** Lets a newer question in between two slices of work. */
const breathe = () => new Promise((resolve) => setTimeout(resolve));

self.onmessage = async ({ data: { homesMw } }: MessageEvent<Question>) => {
  newest += 1;
  const mine = newest;
  await ready;
  const cells = new Float32Array(COLUMNS * ROWS);
  const tell = (exact: boolean) => self.postMessage({ homesMw, cells, exact } satisfies Answer);
  let size = 0;
  let sliceEnds = performance.now() + 30;
  for (const block of order()) {
    if (size !== 0 && block.size !== size) tell(false);
    size = block.size;
    if (performance.now() > sliceEnds) {
      await breathe();
      if (mine !== newest) return;
      sliceEnds = performance.now() + 30;
    }
    const settings = { homesMw, roundTripS: roundTripOf(block.column), inertiaS: inertiaOf(block.row) };
    fill(cells, block, cutThroughCloud(settings));
  }
  tell(true);
};
