//! Shared by the test binaries: the committed scenario and a fleet built from it.
#![allow(dead_code)] // each test binary uses its own part

use island_core::{Case, DroopCurve, Fleet, Run, Scenario};

pub fn scenario() -> Scenario {
    toml::from_str(include_str!("../../../../../../scenario/island.toml")).expect("scenario/island.toml")
}

/// The curve one home is ordered to follow when the scenario's award is spread over its fleet.
pub fn curve(s: &Scenario) -> DroopCurve {
    DroopCurve {
        nominal_uhz: 50_000_000,
        deadband_uhz: 15_000,
        full_at_uhz: 500_000,
        power_limit_w: (s.homes.awarded_mw * 1e6) as i32 / s.homes.count as i32,
    }
}

/// `homes` armed homes, four fifths full.
pub fn fleet(s: &Scenario, homes: usize) -> Fleet {
    let capacity_j = s.homes.capacity_kwh * 3.6e6;
    let mut fleet = Fleet::new(s.droop.inverter_lag_s);
    for _ in 0..homes {
        let home = fleet.add(capacity_j * 0.8, capacity_j * s.homes.household_floor);
        fleet.set_curve(home, Some(curve(s)));
    }
    fleet
}

pub struct Told {
    pub nadir_hz: f64,
    pub nadir_after_trip_s: f64,
    pub first_cut_after_trip_s: Option<f64>,
    pub homes_energy_mj: f64,
    /// (seconds, Hz, homes MW, cut MW), ten times a second.
    pub trace: Vec<[f64; 4]>,
}

pub fn tell(s: &Scenario, case: Case, seconds: u32) -> Told {
    let mut homes = fleet(s, 1);
    let mut run = Run::new(s, case, 1);
    let mut told = Told {
        nadir_hz: s.grid.nominal_hz,
        nadir_after_trip_s: 0.0,
        first_cut_after_trip_s: None,
        homes_energy_mj: 0.0,
        trace: Vec::new(),
    };
    for step in 1..=seconds * island_core::STEPS_PER_S {
        run.step(&mut homes);
        let t = f64::from(step) / 1000.0;
        told.homes_energy_mj += run.homes_mw() / 1000.0;
        if run.grid().cut_mw() > 0.0 && told.first_cut_after_trip_s.is_none() {
            // Relays act at the start of a step.
            told.first_cut_after_trip_s = Some(t - 0.001 - s.trip.at_s);
        }
        if run.grid().frequency_hz() < told.nadir_hz {
            told.nadir_hz = run.grid().frequency_hz();
            told.nadir_after_trip_s = t - s.trip.at_s;
        }
        if step % 100 == 0 {
            told.trace
                .push([t, run.grid().frequency_hz(), run.homes_mw(), run.grid().cut_mw()]);
        }
    }
    told
}
