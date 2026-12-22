//! The browser's module, run without a browser: the three cases as JSON, for `conformance/sweep.py` to compare.
#![allow(missing_docs, dead_code)]

// Included and not linked: as soon as the library is also an `rlib`, link-time optimisation is off and the module grows by a fifth.
#[path = "../src/lib.rs"]
mod module;

use module::{Case, Island};

fn main() {
    let runs: Vec<String> = [("A", Case::A), ("B", Case::B), ("C", Case::C)]
        .into_iter()
        .map(|(name, case)| {
            let mut island = Island::new(case, None, None, None).unwrap_or_else(|_| unreachable!("a valid scenario"));
            island.step_to(150.0);
            let nadir = island.nadir_hz();
            let hz: Vec<f64> = island.frequency_hz(0).into_iter().map(f64::from).collect(); // all their digits
            format!("\"{name}\":{{\"nadir_hz\":{nadir},\"hz\":{hz:?}}}")
        })
        .collect();
    println!("{{{}}}", runs.join(","));
}
