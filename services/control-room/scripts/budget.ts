// What a first visit downloads, compressed, without the fonts. Fails above the limit.
import { readdirSync, readFileSync } from "node:fs";
import { gzipSync } from "node:zlib";

const LIMIT_KB = 200;
const folder = new URL("../dist/demo/", import.meta.url);
const files = [
  "index.html",
  "icon.svg",
  ...readdirSync(new URL("assets/", folder)).map((name) => `assets/${name}`),
].filter((name) => !name.endsWith(".woff2"));
let total = 0;
for (const name of files) {
  const kb = gzipSync(readFileSync(new URL(name, folder)), { level: 9 }).length / 1000;
  total += kb;
  console.log(`${kb.toFixed(1).padStart(7)} KB  ${name}`);
}
console.log(`${total.toFixed(1).padStart(7)} KB  in all, of ${LIMIT_KB} KB allowed`);
if (total > LIMIT_KB) process.exitCode = 1;
