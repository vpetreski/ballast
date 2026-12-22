//! What must hold for any island, not only for the committed one.
#![allow(clippy::pedantic, clippy::unwrap_used, missing_docs)]

mod common;

use common::{scenario, tell};
use island_core::{Case, DroopCurve, Fleet, Grid, Scenario, scenario::STAGES};
use proptest::prelude::*;

/// An island whose plant and relays never act: a pure swing equation with load damping.
fn bare(demand_mw: f64, inertia_s: f64, damping: f64, lost_mw: f64) -> Scenario {
    let mut s = scenario();
    s.grid.demand_mw = demand_mw;
    s.grid.inertia_s = inertia_s;
    s.grid.load_damping_per_hz = damping;
    s.trip.lost_mw = lost_mw;
    s.trip.at_s = 0.0;
    s.recovery.start_s = 1e6;
    s.governor.headroom_mw = 0.0;
    s.governor.footroom_mw = 0.0;
    s.shedding.stages_hz = [0.0; STAGES];
    s
}

fn deviations(s: &Scenario, seconds: u32) -> impl Iterator<Item = (f64, f64)> {
    let mut grid = Grid::new(s.clone());
    let nominal = s.grid.nominal_hz;
    (1..=seconds * 1000).map(move |step| {
        grid.step(0.0);
        (f64::from(step) / 1000.0, grid.frequency_hz() - nominal)
    })
}

/// Susanto et al. 2020, equations 6 to 9: a reserve that rises as `PFR (1 - exp(-t / tau))`. Their example, with a lag of 2 s.
#[test]
fn a_lagged_reserve_follows_its_closed_form() {
    let (reserve, tau) = (270.0, 2.0);
    let mut s = bare(2000.0, 9000.0 / 2000.0, 0.04, 300.0);
    s.governor.headroom_mw = reserve;
    s.governor.time_constant_s = tau;
    s.governor.droop = 1e-12; // any fall at all asks for the whole reserve
    let relief = 0.04 * 2000.0;
    let two_h = 2.0 * 9000.0 / 50.0;
    let exact = |t: f64| {
        let decay = (-relief * t / two_h).exp();
        (reserve - 300.0) / relief * (1.0 - decay) - reserve * tau / (relief * tau - two_h) * ((-t / tau).exp() - decay)
    };
    let (mut nadir_at, mut nadir) = (0.0, 0.0);
    for (t, hz) in deviations(&s, 30) {
        assert!((hz - exact(t)).abs() < 5e-4, "at {t} s: {hz} against {}", exact(t));
        if hz < nadir {
            (nadir_at, nadir) = (t, hz);
        }
    }
    assert!(
        (nadir + 0.97403).abs() < 5e-4 && (nadir_at - 3.458_f64).abs() < 0.005,
        "{nadir} Hz at {nadir_at} s"
    );
}

fn a_curve() -> impl Strategy<Value = Option<DroopCurve>> {
    let curve = (0_i64..100_000, 1_i64..1_000_000, 1..=10_000).prop_map(|(deadband_uhz, slope, power_limit_w)| {
        Some(DroopCurve {
            nominal_uhz: 50_000_000,
            deadband_uhz,
            full_at_uhz: deadband_uhz + slope,
            power_limit_w,
        })
    });
    prop_oneof![1 => Just(None), 4 => curve]
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(64))]

    /// Without governor, `f(t) = -(lost / D') (1 - exp(-t / T0))` with `D' = D S` and `T0 = 2 H S / (f0 D')`.
    #[test]
    fn damping_alone_follows_its_closed_form(
        demand in 100.0..30_000.0, inertia in 1.0..10.0, damping in 0.005..0.05, share in 0.01..0.3,
    ) {
        let lost = demand * share;
        let relief = damping * demand;
        let t0 = 2.0 * inertia * demand / (50.0 * relief);
        for (t, hz) in deviations(&bare(demand, inertia, damping, lost), 30) {
            let exact = -(lost / relief) * (1.0 - (-t / t0).exp());
            prop_assert!((hz - exact).abs() < 1e-6, "at {} s: {} against {}", t, hz, exact);
        }
    }

    #[test]
    fn more_inertia_never_gives_a_deeper_nadir(inertia in 1.5..10.0, more in 0.0..5.0) {
        let nadir = |inertia_s| {
            let mut s = scenario();
            s.grid.inertia_s = inertia_s;
            tell(&s, Case::B, 30).nadir_hz
        };
        let (less, more) = (nadir(inertia), nadir(inertia + more));
        prop_assert!(more >= less - 1e-6, "{} Hz with more inertia, {} with less", more, less);
    }

    /// Any sequence of orders and frequencies, on batteries that are almost empty: the household keeps its part, and
    /// every joule that left a battery is one the grid received.
    #[test]
    fn the_household_keeps_its_floor_and_energy_closes(
        homes in prop::collection::vec((0.0..60_000.0, 0.0..30_000.0), 1..8),
        orders in prop::collection::vec((any::<prop::sample::Index>(), a_curve(), 48_000_000_i64..51_000_000, 1..2_000), 1..40),
    ) {
        let mut fleet = Fleet::new(0.15);
        for (stored, floor) in &homes {
            fleet.add(*stored, *floor);
        }
        let (mut exported, mut steps) = (0.0, 0);
        for (home, curve, frequency, lasting) in orders {
            fleet.set_curve(home.index(homes.len()), curve);
            for _ in 0..lasting {
                exported += fleet.step(frequency) / 1000.0;
                steps += 1;
            }
            for (n, (stored, floor)) in homes.iter().enumerate() {
                prop_assert!(fleet.stored_j(n) >= stored.min(*floor));
                prop_assert!(fleet.power_w(n) >= 0.0);
            }
        }
        let mut left = 0.0;
        for (n, (stored, _)) in homes.iter().enumerate() {
            let gone = stored - fleet.stored_j(n);
            let logged = fleet.logged_mj(n) as f64 / 1000.0;
            left += gone;
            // The controller counts whole watts, so it may miss up to one per step and never claims more than left.
            prop_assert!(logged <= gone + 1e-6 && gone - logged <= f64::from(steps) / 1000.0 + 1e-6);
        }
        prop_assert!((left - exported).abs() < 1e-6, "{} J left the batteries, {} J arrived", left, exported);
    }

    #[test]
    fn a_curve_never_owes_more_than_its_limit_nor_less_when_it_is_worse(
        curve in a_curve(), a in any::<i64>(), b in 48_000_000_i64..51_000_000, below in 0_i64..1_000_000,
    ) {
        let Some(curve) = curve else { return Ok(()) };
        prop_assert!((0..=curve.power_limit_w).contains(&curve.power_w(a)));
        prop_assert!(curve.power_w(b - below) >= curve.power_w(b));
    }
}
