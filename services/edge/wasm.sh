#!/usr/bin/env bash
# Builds the browser module into the given directory and proves it in Node. The Dockerfile's `wasm` target runs this.
set -euo pipefail
out=$1
cargo build --locked --profile wasm --target wasm32-unknown-unknown -p island-wasm
wasm-bindgen --target web --out-dir "$out" "${CARGO_TARGET_DIR:-target}/wasm32-unknown-unknown/wasm/island_wasm.wasm"
wasm-opt -Os --strip-debug --strip-producers "$out/island_wasm_bg.wasm" -o "$out/island_wasm_bg.wasm"
node crates/island-wasm/tests/smoke.mjs "$out"
