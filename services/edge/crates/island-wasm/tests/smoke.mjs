// The built module, loaded as a page would load it, must tell the committed case B: node smoke.mjs PKG_DIR
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { pathToFileURL } from "node:url";
import { resolve } from "node:path";

const pkg = resolve(process.argv[2] ?? "pkg");
const { Case, Island, initSync } = await import(pathToFileURL(`${pkg}/island_wasm.js`));
const module = await readFile(`${pkg}/island_wasm_bg.wasm`);
initSync({ module });
const vectors = JSON.parse(await readFile(new URL("../../../../../conformance/vectors/trip.json", import.meta.url)));

for (const name of ["A", "B", "C"]) {
  const island = new Island(Case[name]);
  island.step_to(60);
  const half = island.frequency_hz(0).length;
  const started = performance.now();
  island.step_to(150);
  const ms = performance.now() - started;
  const hz = [...island.frequency_hz(0)];
  assert.equal(hz.length, 150 * Island.samples_per_s());
  assert.deepEqual([...island.frequency_hz(half)], hz.slice(half), "reading in parts gives the same samples");
  const every = Island.samples_per_s() / 10;
  vectors[name].trace.forEach(([t, reference], n) => {
    const ours = hz[(n + 1) * every - 1];
    assert.ok(Math.abs(ours - reference) < 0.002, `${name} at ${t} s: ${ours} against ${reference}`);
  });
  assert.ok(Math.abs(island.nadir_hz - vectors[name].nadir_hz) < 0.002);
  console.log(`ok   case ${name}: nadir ${island.nadir_hz.toFixed(3)} Hz; 90 simulated seconds in ${ms.toFixed(1)} ms`);
}
assert.ok(new Island(Case.B, 20).trip_at_s === 5);
assert.throws(() => new Island(Case.B, Number.NaN), /homes_mw must be between/);
console.log(`ok   ${module.length} bytes of WebAssembly`);
