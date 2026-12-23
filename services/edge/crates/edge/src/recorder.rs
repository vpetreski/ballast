//! What a home writes down about a disturbance, while it happens.
//!
//! All homes measure the same grid, so the frequency column is stored once and each home adds only its own power.

use std::sync::Arc;

use contracts::dispatch::Command;
use island_core::{Fleet, Scenario};

/// The order each home is obeying right now, if any.
pub type Acting = Vec<Option<Arc<Command>>>;

/// A sample is due when the frequency has moved this far, about one hundredth of a home's range...
const MOVED_UHZ: i64 = 5_000;
/// ...but not more often than this...
const SHORTEST_US: i64 = 100_000;
/// ...and at the latest after this.
const LONGEST_US: i64 = 1_000_000;
/// A home closes its book after this much calm. When the replacement plant is up, the frequency dips once more by a few
/// millihertz about 15 s after the homes have let go; with less patience that ripple would become a second story.
const CALM_US: i64 = 30_000_000;

/// One finished disturbance, as every home and every meter saw it.
#[derive(Clone, Debug, PartialEq)]
pub struct Recording {
    pub from_us: i64,
    pub to_us: i64,
    /// (moment, measured frequency), oldest first; the first is `from_us` and the last is `to_us`.
    pub samples: Vec<(i64, i64)>,
    /// Watts per sample and home: `power_w[sample * homes + home]`.
    pub power_w: Vec<i32>,
    /// The order each home tells about. A home without one has only its meter to speak for it.
    pub acting: Acting,
    /// The sample at which each home's own part begins: the first one after its order took force.
    pub since: Vec<usize>,
    /// What each battery's controller counted from there on.
    pub logged_j: Vec<i64>,
    /// What passed through each meter from there on.
    pub metered_j: Vec<i64>,
}

pub struct Recorder {
    /// A home starts writing when it could be asked to act.
    open_below_uhz: i64,
    open: Option<Open>,
}

struct Open {
    recording: Recording,
    logged_mj: Vec<i64>,
    stored_j: Vec<f64>,
    calm_since_us: Option<i64>,
    /// Homes whose order took force since the last sample.
    joining: Vec<(usize, Arc<Command>)>,
}

impl Recorder {
    #[allow(clippy::cast_possible_truncation)] // hertz
    pub fn new(s: &Scenario) -> Self {
        Self {
            open_below_uhz: ((s.grid.nominal_hz - s.droop.deadband_hz) * 1e6).round() as i64,
            open: None,
        }
    }

    /// An order has taken force at this home.
    pub fn joins(&mut self, home: usize, order: &Arc<Command>) {
        if let Some(open) = &mut self.open {
            open.joining.push((home, Arc::clone(order)));
        }
    }

    /// Looks at the grid once per step. Returns the recording when the disturbance is over.
    pub fn observe(&mut self, now_us: i64, measured_uhz: i64, fleet: &Fleet, acting: &Acting) -> Option<Recording> {
        let disturbed = measured_uhz < self.open_below_uhz;
        let Some(open) = &mut self.open else {
            if disturbed {
                let mut open = Open::new(now_us, fleet, acting);
                open.sample(now_us, measured_uhz, fleet);
                self.open = Some(open);
            }
            return None;
        };
        if disturbed {
            open.calm_since_us = None;
        } else if now_us - *open.calm_since_us.get_or_insert(now_us) >= CALM_US {
            return self.close(now_us, measured_uhz, fleet);
        }
        open.sample_if_due(now_us, measured_uhz, fleet);
        None
    }

    /// Ends an open recording now.
    pub fn close(&mut self, now_us: i64, measured_uhz: i64, fleet: &Fleet) -> Option<Recording> {
        let mut open = self.open.take()?;
        open.sample(now_us, measured_uhz, fleet);
        let mut recording = open.recording;
        recording.to_us = now_us;
        for home in 0..fleet.len() {
            recording
                .logged_j
                .push((fleet.logged_mj(home) - open.logged_mj[home]) / 1000);
            #[allow(clippy::cast_possible_truncation)] // joules of one battery
            recording
                .metered_j
                .push((open.stored_j[home] - fleet.stored_j(home)) as i64);
        }
        Some(recording)
    }
}

impl Open {
    fn new(now_us: i64, fleet: &Fleet, acting: &Acting) -> Self {
        Self {
            recording: Recording {
                from_us: now_us,
                to_us: now_us,
                samples: Vec::new(),
                power_w: Vec::new(),
                logged_j: Vec::with_capacity(fleet.len()),
                metered_j: Vec::with_capacity(fleet.len()),
                acting: acting.clone(),
                since: vec![0; fleet.len()],
            },
            logged_mj: (0..fleet.len()).map(|h| fleet.logged_mj(h)).collect(),
            stored_j: (0..fleet.len()).map(|h| fleet.stored_j(h)).collect(),
            calm_since_us: None,
            joining: Vec::new(),
        }
    }

    fn sample_if_due(&mut self, now_us: i64, measured_uhz: i64, fleet: &Fleet) {
        let Some((at, frequency)) = self.recording.samples.last() else {
            return;
        };
        let (waited, moved) = (now_us - at, (measured_uhz - frequency).abs());
        let news = moved >= MOVED_UHZ || (self.calm_since_us.is_none() && !self.joining.is_empty());
        if waited >= LONGEST_US || (waited >= SHORTEST_US && news) {
            self.sample(now_us, measured_uhz, fleet);
            self.let_in(fleet);
        }
    }

    /// Homes with a new order begin their part at the sample just taken, and what they did under an older one is not told.
    /// Two orders change nothing: one of another award, because a disturbance belongs to the award it began in, and in
    /// calm one that replaces another, because nothing is owed then.
    fn let_in(&mut self, fleet: &Fleet) {
        for (home, order) in std::mem::take(&mut self.joining) {
            match &self.recording.acting[home] {
                Some(told) if told.award_id != order.award_id => {}
                Some(_) if self.calm_since_us.is_some() => self.joining.push((home, order)),
                _ => {
                    self.recording.acting[home] = Some(order);
                    self.recording.since[home] = self.recording.samples.len() - 1;
                    self.logged_mj[home] = fleet.logged_mj(home);
                    self.stored_j[home] = fleet.stored_j(home);
                }
            }
        }
    }

    #[allow(clippy::cast_possible_truncation)] // watts of one battery
    fn sample(&mut self, now_us: i64, measured_uhz: i64, fleet: &Fleet) {
        self.recording.samples.push((now_us, measured_uhz));
        self.recording
            .power_w
            .extend((0..fleet.len()).map(|home| fleet.power_w(home) as i32));
    }
}
