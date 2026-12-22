//! The physics of a small island grid and its home batteries.
//!
//! Pure and `no_std`: no I/O, no clock, no randomness. The simulator, the browser demo and the tests run this same code,
//! and the same inputs give the same bits on every machine. That is what lets the simulator recompute a trip after a crash.
//!
//! ```text
//!  Grid ── frequency ──► Run (delay line) ── what a home measures ──► Fleet ── megawatts ──► Grid
//! ```
#![no_std]
extern crate alloc;

mod droop;
mod fleet;
mod grid;
mod run;
pub mod scenario;

pub use droop::DroopCurve;
pub use fleet::Fleet;
pub use grid::Grid;
pub use run::{Case, Run};
pub use scenario::Scenario;

/// The fixed step of the simulation: one thousand per scenario second.
pub const STEPS_PER_S: u32 = 1000;
/// The same step in microseconds.
pub const STEP_US: i64 = 1_000_000 / STEPS_PER_S as i64;
/// The same step in seconds.
pub(crate) const STEP_S: f64 = 1.0 / STEPS_PER_S as f64;

/// Seconds to the nearest whole number of steps. Negative durations do not exist here and give zero.
#[allow(clippy::cast_possible_truncation, clippy::cast_sign_loss)] // saturating, and scenarios last minutes
pub(crate) fn steps(seconds: f64) -> u64 {
    (seconds * f64::from(STEPS_PER_S) + 0.5) as u64
}
