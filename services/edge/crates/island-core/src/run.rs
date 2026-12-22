use alloc::vec::Vec;

use crate::{Fleet, Grid, Scenario, steps};

/// Which of the three runs is being told.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Case {
    /// Conventional reserve alone: the homes keep their orders and do nothing.
    A,
    /// Every home acts on the frequency it measures itself.
    B,
    /// The same homes and orders, but the frequency reaches them through the cloud, one round trip late.
    C,
}

/// The grid and its homes in one closed loop, from rest.
#[derive(Clone, Debug)]
pub struct Run {
    grid: Grid,
    case: Case,
    nominal_uhz: i64,
    /// How many of the scenario's homes each simulated home stands for.
    each_stands_for: f64,
    /// The last frequencies, newest at `step % len`; long enough for the slowest listener.
    past_uhz: Vec<i64>,
    window: usize,
    round_trip: usize,
    step: usize,
    homes_mw: f64,
}

impl Run {
    /// Starts at rest. `simulated` homes stand for the scenario's whole fleet.
    #[must_use]
    pub fn new(s: &Scenario, case: Case, simulated: usize) -> Self {
        let slots = |seconds| usize::try_from(steps(seconds)).unwrap_or(usize::MAX);
        let window = slots(s.droop.measurement_delay_s).max(1);
        let round_trip = slots(s.cloud_loop.round_trip_s);
        let nominal_uhz = uhz(s.grid.nominal_hz);
        #[allow(clippy::cast_precision_loss)] // fleets are far below 2^52
        let each_stands_for = f64::from(s.homes.count) / simulated.max(1) as f64;
        Self {
            grid: Grid::new(s.clone()),
            case,
            nominal_uhz,
            each_stands_for,
            past_uhz: alloc::vec![nominal_uhz; window + round_trip + 1],
            window,
            round_trip,
            step: 0,
            homes_mw: 0.0,
        }
    }

    /// Advances one step: the homes act on what they know, then the grid feels them.
    pub fn step(&mut self, fleet: &mut Fleet) {
        let slots = self.past_uhz.len();
        self.past_uhz[self.step % slots] = self.frequency_uhz();
        let acted_on = match self.case {
            Case::A => self.nominal_uhz,
            Case::B => self.measured_uhz(),
            Case::C => self.seen(self.window + self.round_trip),
        };
        self.homes_mw = fleet.step(acted_on) * self.each_stands_for / 1e6;
        self.grid.step(self.homes_mw);
        self.step += 1;
    }

    fn seen(&self, steps_ago: usize) -> i64 {
        match self.step.checked_sub(steps_ago) {
            Some(at) => self.past_uhz[at % self.past_uhz.len()],
            None => self.nominal_uhz,
        }
    }

    /// What a home's own instrument shows: the true frequency, one measurement window old.
    #[must_use]
    pub fn measured_uhz(&self) -> i64 {
        self.seen(self.window)
    }

    /// The true frequency now.
    #[must_use]
    pub fn frequency_uhz(&self) -> i64 {
        uhz(self.grid.frequency_hz())
    }

    /// Everything the homes exported in the last step, scaled to the scenario's fleet.
    #[must_use]
    pub fn homes_mw(&self) -> f64 {
        self.homes_mw
    }

    /// The grid itself.
    #[must_use]
    pub fn grid(&self) -> &Grid {
        &self.grid
    }
}

#[allow(clippy::cast_possible_truncation)] // a frequency in microhertz is far below 2^53
fn uhz(hz: f64) -> i64 {
    (hz * 1e6 + 0.5) as i64
}
