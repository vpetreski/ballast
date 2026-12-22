//! The island in a browser.
//!
//! ```js
//! import init, { Case, Island } from "./island_wasm.js";
//! await init();
//! const island = new Island(Case.B);           // or new Island(Case.C, 40, 3.0, 0.5)
//! let drawn = 0;
//! function frame(seconds) {
//!   island.step_to(seconds);                   // only ever moves forward
//!   const hz = island.frequency_hz(drawn);     // a Float32Array with the samples not drawn yet
//!   drawn += hz.length;                        // sample n was taken at (n + 1) / Island.samples_per_s()
//! }
//! ```
#![allow(clippy::float_cmp)] // in the glue wasm-bindgen writes for the enum

use island_core::{Case as CoreCase, DroopCurve, Fleet, Run, STEPS_PER_S, Scenario};
use wasm_bindgen::prelude::*;

const SAMPLES_PER_S: u32 = 50;
/// The longest run a page may ask for. A stray number must not freeze the browser.
const LONGEST_S: f64 = 600.0;

fn scenario() -> Scenario {
    use island_core::scenario::{
        CloudLoop, Detector, Droop, Governor, GridParams, Homes, Recovery, Scenario, Shedding, Trip,
    };
    include!(concat!(env!("OUT_DIR"), "/scenario.rs"))
}

/// Which of the three runs to tell.
#[wasm_bindgen]
#[derive(Clone, Copy, Debug)]
pub enum Case {
    /// Conventional reserve alone.
    A,
    /// Homes that act on the frequency they measure themselves.
    B,
    /// The same homes, commanded through the cloud.
    C,
}

/// One run of the island, from rest through the trip.
#[wasm_bindgen]
#[derive(Debug)]
pub struct Island {
    run: Run,
    homes: Fleet,
    trip_at_s: f64,
    steps: u32,
    nadir_hz: f64,
    frequency_hz: Vec<f32>,
    homes_mw: Vec<f32>,
    cut_mw: Vec<f32>,
}

#[wasm_bindgen]
impl Island {
    /// Any number left out keeps its value from `scenario/island.toml`.
    ///
    /// # Errors
    /// Throws when a number lies outside what the model is meant for.
    #[wasm_bindgen(constructor)]
    pub fn new(
        case: Case,
        homes_mw: Option<f64>,
        inertia_s: Option<f64>,
        round_trip_s: Option<f64>,
    ) -> Result<Island, JsError> {
        let mut s = scenario();
        let labels_mw = f64::from(s.homes.count) * f64::from(s.homes.rated_power_w) / 1e6;
        s.homes.awarded_mw = within("homes_mw", homes_mw, s.homes.awarded_mw, 0.0, labels_mw)?;
        s.grid.inertia_s = within("inertia_s", inertia_s, s.grid.inertia_s, 0.5, 20.0)?;
        s.cloud_loop.round_trip_s = within("round_trip_s", round_trip_s, s.cloud_loop.round_trip_s, 0.0, 10.0)?;

        // Every home is alike here, so one stands for all.
        let full_j = s.homes.capacity_kwh * 3.6e6;
        let mut homes = Fleet::new(s.droop.inverter_lag_s);
        let home = homes.add(full_j, full_j * s.homes.household_floor);
        homes.set_curve(home, Some(curve(&s)));
        let case = match case {
            Case::A => CoreCase::A,
            Case::B => CoreCase::B,
            Case::C => CoreCase::C,
        };
        Ok(Island {
            run: Run::new(&s, case, 1),
            homes,
            trip_at_s: s.trip.at_s,
            steps: 0,
            nadir_hz: s.grid.nominal_hz,
            frequency_hz: Vec::new(),
            homes_mw: Vec::new(),
            cut_mw: Vec::new(),
        })
    }

    /// Runs until `seconds` after the start, or does nothing if that moment has passed.
    #[allow(clippy::cast_possible_truncation, clippy::cast_sign_loss)] // clamped; an f32 is finer than a pixel
    pub fn step_to(&mut self, seconds: f64) {
        let until = (seconds.min(LONGEST_S) * f64::from(STEPS_PER_S)) as u32;
        while self.steps < until {
            self.run.step(&mut self.homes);
            self.steps += 1;
            self.nadir_hz = self.nadir_hz.min(self.run.grid().frequency_hz());
            if self.steps.is_multiple_of(STEPS_PER_S / SAMPLES_PER_S) {
                self.frequency_hz.push(self.run.grid().frequency_hz() as f32);
                self.homes_mw.push(self.run.homes_mw() as f32);
                self.cut_mw.push(self.run.grid().cut_mw() as f32);
            }
        }
    }

    /// Samples taken per simulated second.
    #[must_use]
    pub fn samples_per_s() -> u32 {
        SAMPLES_PER_S
    }

    /// Grid frequency in Hz, from sample `from` on.
    #[must_use]
    pub fn frequency_hz(&self, from: usize) -> Vec<f32> {
        since(&self.frequency_hz, from)
    }

    /// What the homes export together in MW, from sample `from` on.
    #[must_use]
    pub fn homes_mw(&self, from: usize) -> Vec<f32> {
        since(&self.homes_mw, from)
    }

    /// Demand cut off by the relays in MW, from sample `from` on.
    #[must_use]
    pub fn cut_mw(&self, from: usize) -> Vec<f32> {
        since(&self.cut_mw, from)
    }

    /// The lowest frequency so far, in Hz.
    #[wasm_bindgen(getter)]
    #[must_use]
    pub fn nadir_hz(&self) -> f64 {
        self.nadir_hz
    }

    /// When the unit trips, in seconds after the start.
    #[wasm_bindgen(getter)]
    #[must_use]
    pub fn trip_at_s(&self) -> f64 {
        self.trip_at_s
    }
}

fn since(samples: &[f32], from: usize) -> Vec<f32> {
    samples.get(from..).unwrap_or_default().to_vec()
}

fn within(name: &str, asked: Option<f64>, usual: f64, low: f64, high: f64) -> Result<f64, JsError> {
    let value = asked.unwrap_or(usual);
    if (low..=high).contains(&value) {
        Ok(value)
    } else {
        Err(JsError::new(&format!("{name} must be between {low} and {high}")))
    }
}

/// One home's share of the award, on the scenario's line.
#[allow(clippy::cast_possible_truncation)] // hertz and watts of one home
fn curve(s: &Scenario) -> DroopCurve {
    DroopCurve {
        nominal_uhz: (s.grid.nominal_hz * 1e6).round() as i64,
        deadband_uhz: (s.droop.deadband_hz * 1e6).round() as i64,
        full_at_uhz: (s.droop.full_at_hz * 1e6).round() as i64,
        power_limit_w: (s.homes.awarded_mw * 1e6 / f64::from(s.homes.count)) as i32,
    }
}
