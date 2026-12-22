//! The Rust island against the vectors of the Python one.
#![allow(clippy::pedantic, clippy::unwrap_used, missing_docs)]

mod common;

use common::{scenario, tell};
use island_core::{Case, DroopCurve};
use serde_json::Value;

#[test]
fn droop_matches_every_vector_exactly() {
    let v: Value = serde_json::from_str(include_str!("../../../../../conformance/vectors/droop.json")).unwrap();
    let int = |name: &str| v[name].as_i64().unwrap();
    let curve = DroopCurve {
        nominal_uhz: int("nominal_uhz"),
        deadband_uhz: int("deadband_uhz"),
        full_at_uhz: int("full_at_uhz"),
        power_limit_w: int("power_limit_w") as i32,
    };
    for case in v["cases"].as_array().unwrap() {
        assert_eq!(
            i64::from(curve.power_w(case["frequency_uhz"].as_i64().unwrap())),
            case["power_w"],
            "{case}"
        );
    }
}

/// How far the two may drift apart, and why it is not zero. The reference steps with explicit Euler, whose error grows
/// with its 1 ms step; this one uses the midpoint rule. With a ten times finer step the reference moves towards us: its
/// case B nadir goes from 49.195178 to 49.194933 Hz, ours is 49.194874. The rest is the whole watts our homes export.
const HZ: f64 = 0.002;
const MW: f64 = 0.2;
const SECONDS: f64 = 0.002;

fn agrees(case: Case, name: &str) {
    let all: Value = serde_json::from_str(include_str!("../../../../../conformance/vectors/trip.json")).unwrap();
    let theirs = &all[name];
    let ours = tell(&scenario(), case, 150);
    let near = |what: &str, ours: f64, theirs: f64, tolerance: f64| {
        assert!(
            (ours - theirs).abs() <= tolerance,
            "{name}, {what}: ours {ours}, reference {theirs}"
        );
    };
    let number = |field: &str| theirs[field].as_f64().unwrap();

    near("nadir", ours.nadir_hz, number("nadir_hz"), HZ);
    near(
        "time of nadir",
        ours.nadir_after_trip_s,
        number("nadir_after_trip_s"),
        SECONDS,
    );
    near(
        "energy",
        ours.homes_energy_mj,
        number("homes_energy_mj"),
        number("homes_energy_mj") * 0.001,
    );
    let cut_at = theirs["first_cut_after_trip_s"].as_f64();
    assert_eq!(
        ours.first_cut_after_trip_s.is_some(),
        cut_at.is_some(),
        "{name}: only one of us cut customers off"
    );
    near(
        "first cut",
        ours.first_cut_after_trip_s.unwrap_or(0.0),
        cut_at.unwrap_or(0.0),
        SECONDS,
    );

    let trace = theirs["trace"].as_array().unwrap();
    assert_eq!(ours.trace.len(), trace.len());
    for ([t, hz, homes_mw, cut_mw], row) in ours.trace.iter().zip(trace) {
        near(&format!("frequency at {t} s"), *hz, row[1].as_f64().unwrap(), HZ);
        near(&format!("homes at {t} s"), *homes_mw, row[2].as_f64().unwrap(), MW);
        near(
            &format!("customers cut at {t} s"),
            *cut_mw,
            row[3].as_f64().unwrap(),
            1e-9,
        );
    }
}

#[test]
fn without_homes_matches_the_reference() {
    agrees(Case::A, "A");
}

#[test]
fn homes_acting_alone_match_the_reference() {
    agrees(Case::B, "B");
}

#[test]
fn homes_behind_the_cloud_match_the_reference() {
    agrees(Case::C, "C");
}
