//! `scenario/island.toml` as types. Field names and units are those of the file.
//!
//! With the `serde` feature the file deserializes straight into [`Scenario`]; sections nobody here needs are ignored.
#![allow(missing_docs)] // the file itself documents every value and where it comes from

/// Number of load-shedding stages. An array, so that a scenario is a plain constant in the browser build.
pub const STAGES: usize = 9;

macro_rules! sections {
    ($($(#[$doc:meta])* $name:ident { $($field:ident: $kind:ty),+ $(,)? })+) => {$(
        $(#[$doc])*
        #[derive(Clone, Debug, PartialEq)]
        #[cfg_attr(feature = "serde", derive(serde::Deserialize))]
        pub struct $name { $(pub $field: $kind),+ }
    )+};
}

sections! {
    /// Everything that decides how the island behaves.
    Scenario {
        grid: GridParams, trip: Trip, governor: Governor, recovery: Recovery, detector: Detector, shedding: Shedding,
        homes: Homes, droop: Droop, cloud_loop: CloudLoop,
    }
    GridParams { nominal_hz: f64, demand_mw: f64, inertia_s: f64, load_damping_per_hz: f64 }
    Trip { lost_mw: f64, at_s: f64 }
    Governor { headroom_mw: f64, footroom_mw: f64, time_constant_s: f64, droop: f64, rating_mw: f64 }
    Recovery { start_s: f64, ramp_s: f64 }
    Detector { open_below_hz: f64, close_above_hz: f64, close_after_s: f64 }
    Shedding { stages_hz: [f64; STAGES], stage_share: [f64; STAGES], relay_delay_s: f64 }
    Homes {
        count: u32, rated_power_w: i32, capacity_kwh: f64, household_floor: f64, awarded_mw: f64, districts: u32,
        concentrators: u32,
    }
    Droop { deadband_hz: f64, full_at_hz: f64, measurement_delay_s: f64, inverter_lag_s: f64 }
    CloudLoop { round_trip_s: f64 }
}
