// Starts the browser module in Node, once, from the same bytes the page loads.
import { readFileSync } from "node:fs";
import init from "../../vendor/island/island_wasm.js";

await init({
  module_or_path: readFileSync(new URL("../../vendor/island/island_wasm_bg.wasm", import.meta.url)),
});
