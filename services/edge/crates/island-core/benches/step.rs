//! What one millisecond of scenario costs: `cargo bench -p island-core`.
#![allow(missing_docs, clippy::pedantic)]

#[path = "../tests/common/mod.rs"]
mod common;

use criterion::{Criterion, criterion_group, criterion_main};
use island_core::{Case, Run};

fn step(c: &mut Criterion) {
    let s = common::scenario();
    let mut group = c.benchmark_group("one_step");
    for homes in [50, 10_000] {
        group.bench_function(format!("{homes}_homes"), |b| {
            let start = (common::fleet(&s, homes), Run::new(&s, Case::B, homes));
            let (mut fleet, mut run) = start.clone();
            b.iter(|| {
                if run.grid().elapsed_us() >= 150_000_000 {
                    (fleet, run) = start.clone();
                }
                run.step(&mut fleet);
            });
        });
    }
    group.finish();
}

criterion_group!(benches, step);
criterion_main!(benches);
