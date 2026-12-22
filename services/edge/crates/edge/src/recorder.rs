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
    /// What each battery's controller counted.
    pub logged_j: Vec<i64>,
    /// What passed through each meter.
    pub metered_j: Vec<i64>,
    pub acting: Acting,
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
}

impl Recorder {
    #[allow(clippy::cast_possible_truncation)] // hertz
    pub fn new(s: &Scenario) -> Self {
        Self {
            open_below_uhz: ((s.grid.nominal_hz - s.droop.deadband_hz) * 1e6).round() as i64,
            open: None,
        }
    }

    /// Looks at the grid once per step. Returns the recording when the disturbance is over.
    pub fn observe(&mut self, now_us: i64, measured_uhz: i64, fleet: &Fleet, acting: &Acting) -> Option<Recording> {
        let disturbed = measured_uhz < self.open_below_uhz;
        if self.open.is_none() {
            if disturbed {
                let mut open = Open::new(now_us, fleet, acting);
                open.sample(now_us, measured_uhz, fleet);
                self.open = Some(open);
            }
            return None;
        }
        let open = self.open.as_mut()?;
        open.sample_if_due(now_us, measured_uhz, fleet);
        // A home armed in the middle takes part from then on.
        for (first, now) in open.recording.acting.iter_mut().zip(acting) {
            if first.is_none() && now.is_some() {
                first.clone_from(now);
            }
        }
        if disturbed {
            open.calm_since_us = None;
            return None;
        }
        let calm_since = *open.calm_since_us.get_or_insert(now_us);
        if now_us - calm_since < CALM_US {
            None
        } else {
            self.close(now_us, measured_uhz, fleet)
        }
    }

    /// Ends an open recording now.
    pub fn close(&mut self, now_us: i64, measured_uhz: i64, fleet: &Fleet) -> Option<Recording> {
        let mut open = self.open.take()?;
        if open.recording.samples.last().is_some_and(|(at, _)| *at < now_us) {
            open.sample(now_us, measured_uhz, fleet);
        }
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
            },
            logged_mj: (0..fleet.len()).map(|h| fleet.logged_mj(h)).collect(),
            stored_j: (0..fleet.len()).map(|h| fleet.stored_j(h)).collect(),
            calm_since_us: None,
        }
    }

    fn sample_if_due(&mut self, now_us: i64, measured_uhz: i64, fleet: &Fleet) {
        let Some((at, frequency)) = self.recording.samples.last() else {
            return;
        };
        let (waited, moved) = (now_us - at, (measured_uhz - frequency).abs());
        if waited >= LONGEST_US || (waited >= SHORTEST_US && moved >= MOVED_UHZ) {
            self.sample(now_us, measured_uhz, fleet);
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
