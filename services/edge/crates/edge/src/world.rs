//! The island in motion: one thread, one thousand steps per scenario second, no network and no disk.
//!
//! Everything that happened to the island follows from the trip, the orders and the faults, all of which are on disk
//! before they get here. After a crash the same trip is recomputed from its beginning, which takes seconds.

use std::{
    collections::VecDeque,
    sync::{Arc, Mutex, mpsc},
    time::Duration,
};

use contracts::dispatch::{Command, CommandKind};
use island_core::{Case, Fleet, Run, STEP_US, Scenario};
use serde::{Deserialize, Serialize};
use tokio::sync::watch;

use crate::{
    clock, home,
    keeper::Island,
    recorder::{Acting, Recorder, Recording},
};

/// A run lasts as long as the reference model's: recovery is over by then.
pub const RUN_US: i64 = 150_000_000;
/// How far a device with a wrong clock runs ahead.
const SKEW_US: i64 = 30_000_000;
/// Readings older than this are of no use to anybody.
const STALE_US: i64 = 1_000_000;
/// Steps of a run computed in one go, so that a world that is behind still listens and shows itself.
const BITE: u32 = 2_000;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Trip {
    #[serde(with = "CaseName")]
    pub case: Case,
    /// When the run starts from rest; the unit is lost `trip.at_s` later.
    pub began_us: i64,
    /// Recordings that began before this moment are on disk already.
    pub recorded_until_us: i64,
}

#[derive(Serialize, Deserialize)]
#[serde(remote = "Case")]
enum CaseName {
    A,
    B,
    C,
}

/// Switches for the chaos tests.
#[derive(Clone, Debug, Default, PartialEq, Serialize, Deserialize)]
#[serde(default, deny_unknown_fields)]
pub struct Faults {
    /// Signs evidence for half as much again as it delivered. Its meter does not.
    pub lying_device: Option<String>,
    /// Stamps everything it says 30 s ahead.
    pub clock_skew_device: Option<String>,
    /// The share of homes, 0 to 1, that hold the right order and follow a curve half as steep.
    pub wrong_curve_share: f64,
}

impl Faults {
    pub fn skew_us(&self, device_id: &str) -> i64 {
        if self.clock_skew_device.as_deref() == Some(device_id) {
            SKEW_US
        } else {
            0
        }
    }

    /// Spreads the affected homes evenly over the island, the same ones every time.
    fn has_wrong_curve(&self, home: usize) -> bool {
        const GOLDEN: f64 = 0.618_033_988_749_895;
        #[allow(clippy::cast_precision_loss)]
        let place = ((home + 1) as f64 * GOLDEN).fract();
        place < self.wrong_curve_share
    }
}

/// What the keeper tells the world, always after writing it down.
pub enum Decided {
    Order {
        home: usize,
        from_us: i64,
        order: Arc<Command>,
    },
    Trip(Trip),
    Faults(Faults),
}

/// One live reading, before it becomes a message.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Reading {
    pub home: usize,
    pub at_us: i64,
    /// True scenario milliseconds: grows whatever the device's own clock says, and across restarts.
    pub sequence: i64,
    pub frequency_uhz: i64,
    pub power_w: i32,
    pub stored_j: i64,
}

/// Where the world's news goes. Nothing here may block.
pub trait News {
    /// Live readings of one moment, in the order of the homes.
    fn readings(&mut self, readings: Vec<Reading>);
    /// An order reached the running physics only after its time and acts from this moment on.
    fn in_force(&mut self, home: usize, order: &Command, from_us: i64);
    fn recorded(&mut self, recording: Recording);
    fn finished(&mut self, stored_j: Vec<f64>);
}

#[derive(Clone, Copy, Debug, Default)]
pub struct Status {
    pub now_us: i64,
    pub frequency_uhz: i64,
    pub armed: usize,
    pub homes_w: i64,
    pub customers_cut_w: i64,
    /// How far the physics is behind the scenario clock.
    pub behind_us: i64,
    /// Mean cost of the latest batch of steps.
    pub step_ns: i64,
}

struct Running {
    trip: Trip,
    run: Run,
}

impl Running {
    fn now_us(&self) -> i64 {
        self.trip.began_us + self.run.grid().elapsed_us()
    }
}

pub struct World {
    scenario: Scenario,
    nominal_uhz: i64,
    now_us: i64,
    fleet: Fleet,
    running: Option<Running>,
    recorder: Recorder,
    faults: Faults,
    skewed: Option<usize>,
    /// Orders not yet in force, oldest first.
    coming: VecDeque<(i64, usize, Arc<Command>)>,
    held: Vec<Option<Arc<Command>>>,
    acting: Acting,
    armed: usize,
    /// The next moment an order starts or ends by itself.
    next_change_us: i64,
}

impl World {
    #[allow(clippy::cast_possible_truncation)] // hertz
    pub fn new(scenario: Scenario, now_us: i64, stored_j: &[f64], faults: Faults, trip: Option<Trip>) -> Self {
        let floor_j = scenario.homes.capacity_kwh * 3.6e6 * scenario.homes.household_floor;
        let mut fleet = Fleet::new(scenario.droop.inverter_lag_s);
        for stored in stored_j {
            fleet.add(*stored, floor_j);
        }
        let mut world = Self {
            nominal_uhz: (scenario.grid.nominal_hz * 1e6).round() as i64,
            recorder: Recorder::new(&scenario),
            scenario,
            now_us: now_us - now_us.rem_euclid(STEP_US),
            fleet,
            running: None,
            faults: Faults::default(),
            skewed: None,
            coming: VecDeque::new(),
            held: vec![None; stored_j.len()],
            acting: vec![None; stored_j.len()],
            armed: 0,
            next_change_us: i64::MAX,
        };
        world.hear(Decided::Faults(faults));
        if let Some(trip) = trip {
            world.hear(Decided::Trip(trip));
        }
        world
    }

    pub fn hear(&mut self, decided: Decided) {
        match decided {
            Decided::Order { home, from_us, order } => self.coming.push_back((from_us, home, order)),
            Decided::Trip(trip) => {
                let run = Run::new(&self.scenario, trip.case, self.fleet.len());
                self.running = Some(Running { trip, run });
            }
            Decided::Faults(faults) => {
                self.skewed = faults.clock_skew_device.as_deref().and_then(home::index_of);
                self.faults = faults;
                self.next_change_us = i64::MIN; // look at every home again
            }
        }
    }

    /// Brings the world towards `until_us`, and says whether it got there. After a gap only the last second is told
    /// live; a run is always computed in full.
    pub fn advance(&mut self, until_us: i64, news: &mut impl News) -> bool {
        let recent = until_us - STALE_US;
        if self.now_us < recent {
            self.now_us = recent - recent.rem_euclid(STEP_US);
        }
        for _ in 0..BITE {
            if self.run_us() >= self.now_us {
                if self.now_us + STEP_US > until_us {
                    return true;
                }
                self.now_us += STEP_US;
            }
            if self.running.is_some() {
                self.step_run(news);
            }
            // While the run is catching up, what the homes measure is not yet what they measure now.
            if self.run_us() >= self.now_us {
                self.obey(self.now_us, news);
                self.read_out(news);
            }
        }
        false
    }

    /// The moment the physics has reached. Without a run there is nothing to compute.
    fn run_us(&self) -> i64 {
        self.running.as_ref().map_or(self.now_us, Running::now_us)
    }

    fn step_run(&mut self, news: &mut impl News) {
        self.obey(self.run_us(), news);
        let Some(Running { trip, run }) = self.running.as_mut() else {
            return;
        };
        run.step(&mut self.fleet);
        let (at_us, measured) = (trip.began_us + run.grid().elapsed_us(), run.measured_uhz());
        let over = at_us - trip.began_us >= RUN_US;
        let recording = if over {
            self.recorder.close(at_us, measured, &self.fleet)
        } else {
            self.recorder.observe(at_us, measured, &self.fleet, &self.acting)
        };
        if let Some(recording) = recording.filter(|r| r.from_us >= trip.recorded_until_us) {
            news.recorded(recording);
        }
        if over {
            self.running = None;
            news.finished((0..self.fleet.len()).map(|home| self.fleet.stored_j(home)).collect());
        }
    }

    /// Puts the orders in force that are due by `at_us`.
    fn obey(&mut self, at_us: i64, news: &mut impl News) {
        let mid_run = self.running.as_ref().is_some_and(|r| r.trip.began_us < at_us);
        while self.coming.front().is_some_and(|(from_us, ..)| *from_us <= at_us) {
            let Some((from_us, home, order)) = self.coming.pop_front() else {
                return;
            };
            let newer = |held: &Arc<Command>| (order.epoch, order.version) > (held.epoch, held.version);
            if self.held[home].as_ref().is_none_or(newer) {
                if mid_run && from_us <= at_us - STEP_US {
                    news.in_force(home, &order, at_us);
                }
                self.held[home] = Some(order);
                self.follow(home, at_us);
            }
        }
        if self.next_change_us <= at_us {
            self.next_change_us = i64::MAX;
            for home in 0..self.held.len() {
                self.follow(home, at_us);
            }
        }
    }

    /// Makes one home follow the order it holds, if that order is in force at this moment.
    fn follow(&mut self, home: usize, at_us: i64) {
        let held = self.held[home]
            .as_ref()
            .filter(|order| order.kind() == CommandKind::Arm);
        if let Some(order) = held {
            for change in [order.valid_from_us, order.until_us] {
                if change > at_us {
                    self.next_change_us = self.next_change_us.min(change);
                }
            }
        }
        let acting = held
            .filter(|order| (order.valid_from_us..order.until_us).contains(&at_us))
            .cloned();
        let mut curve = acting.as_deref().and_then(home::curve);
        if let Some(curve) = &mut curve
            && self.faults.has_wrong_curve(home)
        {
            curve.full_at_uhz = curve.deadband_uhz + 2 * (curve.full_at_uhz - curve.deadband_uhz);
        }
        self.fleet.set_curve(home, curve);
        if let Some(order) = &acting
            && !self.acting[home]
                .as_ref()
                .is_some_and(|before| Arc::ptr_eq(before, order))
        {
            self.recorder.joins(home, order);
        }
        self.armed = self.armed + usize::from(acting.is_some()) - usize::from(self.acting[home].is_some());
        self.acting[home] = acting;
    }

    /// Every home reports once per second, each at its own moment, so that together they show the grid without gaps.
    #[allow(clippy::cast_possible_truncation)] // watts and joules of one battery
    fn read_out(&self, news: &mut impl News) {
        let homes = self.fleet.len();
        let slot = usize::try_from(self.now_us.rem_euclid(1_000_000) / STEP_US).unwrap_or(0);
        let frequency_uhz = self.measured_uhz();
        let speaking = (slot * homes).div_ceil(1000)..((slot + 1) * homes).div_ceil(1000);
        if speaking.is_empty() {
            return;
        }
        news.readings(
            speaking
                .map(|home| Reading {
                    home,
                    at_us: self.now_us + if self.skewed == Some(home) { SKEW_US } else { 0 },
                    sequence: self.now_us / STEP_US,
                    frequency_uhz,
                    power_w: self.fleet.power_w(home) as i32,
                    stored_j: self.fleet.stored_j(home) as i64,
                })
                .collect(),
        );
    }

    fn measured_uhz(&self) -> i64 {
        self.running.as_ref().map_or(self.nominal_uhz, |r| r.run.measured_uhz())
    }

    #[allow(clippy::cast_possible_truncation)] // watts of an island
    pub fn status(&self) -> Status {
        let run = self.running.as_ref().map(|r| &r.run);
        Status {
            now_us: self.now_us,
            frequency_uhz: run.map_or(self.nominal_uhz, Run::frequency_uhz),
            armed: self.armed,
            homes_w: run.map_or(0, |r| (r.homes_mw() * 1e6) as i64),
            customers_cut_w: run.map_or(0, |r| (r.grid().cut_mw() * 1e6) as i64),
            ..Status::default()
        }
    }
}

/// Keeps the world in step with the scenario clock until the keeper is gone.
pub fn turn(
    mut world: World,
    island: &watch::Receiver<Island>,
    decided: &mpsc::Receiver<Decided>,
    news: &mut impl News,
    status: &Mutex<Status>,
) {
    let (mut step_ns, mut there) = (0, true);
    loop {
        // Behind the clock there is no time to rest, only to listen.
        match decided.recv_timeout(if there {
            Duration::from_millis(1)
        } else {
            Duration::ZERO
        }) {
            Ok(first) => {
                world.hear(first);
                for next in decided.try_iter() {
                    world.hear(next);
                }
            }
            Err(mpsc::RecvTimeoutError::Timeout) => {}
            Err(mpsc::RecvTimeoutError::Disconnected) => return,
        }
        let anchor = island.borrow().anchor;
        let (from_us, until_us) = (world.run_us(), anchor.at(clock::wall_us()));
        let watch = clock::stopwatch();
        there = world.advance(until_us, news);
        let steps = (world.run_us() - from_us) / STEP_US;
        if steps > 0 {
            step_ns = i64::try_from(watch.elapsed().as_nanos()).unwrap_or(i64::MAX) / steps;
        }
        let behind_us = anchor.at(clock::wall_us()) - world.run_us();
        if let Ok(mut shown) = status.lock() {
            *shown = Status {
                behind_us,
                step_ns,
                ..world.status()
            };
        }
    }
}

#[cfg(test)]
mod tests {
    use proptest::prelude::*;

    use super::*;
    use crate::home::tests::arm;

    #[derive(Default)]
    struct Heard {
        readings: Vec<Reading>,
        in_force: Vec<(i64, usize, Arc<Command>)>,
        recordings: Vec<Recording>,
        stored_j: Vec<Vec<f64>>,
    }

    impl News for Heard {
        fn readings(&mut self, readings: Vec<Reading>) {
            self.readings.extend(readings);
        }
        fn in_force(&mut self, home: usize, order: &Command, from_us: i64) {
            self.in_force.push((from_us, home, Arc::new(order.clone())));
        }
        fn recorded(&mut self, recording: Recording) {
            self.recordings.push(recording);
        }
        fn finished(&mut self, stored_j: Vec<f64>) {
            self.stored_j.push(stored_j);
        }
    }

    fn scenario() -> Scenario {
        toml::from_str(include_str!("../../../../../scenario/island.toml")).unwrap()
    }

    const FULL_J: f64 = 28_800_000.0;

    fn armed_world(homes: usize, faults: Faults, trip: Option<Trip>) -> World {
        let mut world = World::new(scenario(), 0, &vec![FULL_J; homes], faults, trip);
        for home in 0..homes {
            world.hear(Decided::Order {
                home,
                from_us: 0,
                order: Arc::new(arm(home, 1, 1)),
            });
        }
        world
    }

    fn trip(case: Case) -> Trip {
        Trip {
            case,
            began_us: 10_000,
            recorded_until_us: 0,
        }
    }

    /// Runs one trip in uneven bites, as a real clock would.
    fn tell(world: &mut World) -> Heard {
        tell_with(world, Vec::new())
    }

    /// The same with orders that reach the world at some moment after they were accepted.
    fn tell_with(world: &mut World, orders: Vec<(i64, i64, usize, Command)>) -> Heard {
        let mut heard = Heard::default();
        let mut orders = orders.into_iter().peekable();
        let mut now = 0;
        for bite in [700, 1_000, 5_300, 40_000].into_iter().cycle() {
            now += bite;
            while let Some((_, from_us, home, order)) = orders.next_if(|(reach_us, ..)| *reach_us <= now) {
                let order = Arc::new(order);
                world.hear(Decided::Order { home, from_us, order });
            }
            while !world.advance(now, &mut heard) {}
            if now > RUN_US + 1_000_000 {
                return heard;
            }
        }
        heard
    }

    #[test]
    fn evidence_and_meter_agree_and_match_the_reference_energy() {
        let heard = tell(&mut armed_world(50, Faults::default(), Some(trip(Case::B))));
        let [r] = heard.recordings.as_slice() else {
            panic!("{} recordings", heard.recordings.len())
        };
        // Case B of the vectors: 1147.39 MJ from ten thousand homes.
        for home in 0..50 {
            assert!((r.metered_j[home] - 114_739).abs() < 200, "{} J", r.metered_j[home]);
            assert!(
                (0..=150).contains(&(r.metered_j[home] - r.logged_j[home])),
                "{} J",
                r.logged_j[home]
            );
        }
        assert!(r.acting.iter().all(Option::is_some));
        // The samples alone are enough to find the energy again.
        let from_samples: i64 = (1..r.samples.len())
            .map(|k| i64::from(r.power_w[k * 50] + r.power_w[(k - 1) * 50]) * (r.samples[k].0 - r.samples[k - 1].0) / 2)
            .sum::<i64>()
            / 1_000_000;
        assert!(
            (from_samples - r.metered_j[0]).abs() * 200 < r.metered_j[0],
            "{from_samples} J from the samples"
        );
        assert!(r.samples.len() < 300, "{} samples", r.samples.len());
    }

    #[test]
    fn live_readings_show_the_nadir_and_never_repeat_a_sequence() {
        let heard = tell(&mut armed_world(50, Faults::default(), Some(trip(Case::B))));
        let lowest = heard.readings.iter().map(|r| r.frequency_uhz).min().unwrap();
        assert!((lowest - 49_195_178).abs() < 2_000, "{lowest}");
        for home in 0..50 {
            let mine: Vec<_> = heard
                .readings
                .iter()
                .filter(|r| r.home == home)
                .map(|r| r.sequence)
                .collect();
            assert!(mine.len() >= 150 && mine.is_sorted_by(|a, b| a < b));
        }
    }

    #[test]
    fn homes_stay_armed_and_deliver_nothing_in_case_a() {
        let mut world = armed_world(3, Faults::default(), Some(trip(Case::A)));
        let heard = tell(&mut world);
        assert_eq!(world.status().armed, 3);
        assert_eq!(heard.recordings[0].metered_j, [0, 0, 0]);
        assert_eq!(heard.stored_j, [vec![FULL_J; 3]]);
    }

    #[test]
    fn a_trip_recomputed_after_a_crash_is_the_same_trip() {
        let whole = tell(&mut armed_world(7, Faults::default(), Some(trip(Case::C))));
        // Back after everything is over: one step of the clock, and the whole run at once.
        let mut late = Heard::default();
        let mut world = armed_world(7, Faults::default(), Some(trip(Case::C)));
        while !world.advance(RUN_US * 3, &mut late) {}
        assert!(
            late.readings.iter().all(|r| r.frequency_uhz == 50_000_000),
            "an old frequency told as a new one"
        );
        assert_eq!(whole.recordings, late.recordings);
        assert_eq!(whole.stored_j, late.stored_j);
        // Back after the first recording was stored: it is not told again.
        let stored = Trip {
            recorded_until_us: whole.recordings[0].to_us,
            ..trip(Case::C)
        };
        let mut rest = Heard::default();
        let mut world = armed_world(7, Faults::default(), Some(stored));
        while !world.advance(RUN_US * 3, &mut rest) {}
        assert_eq!(rest.recordings, whole.recordings[1..]);
    }

    proptest! {
        #![proptest_config(ProptestConfig::with_cases(8))]
        /// However late the orders reached the running physics: what is on disk is enough to compute the same run.
        #[test]
        fn a_run_with_orders_in_the_middle_is_recomputed_exactly(
            times in prop::collection::vec((5_100_000_i64..40_000_000, 10_000_i64..60_000), 1..12),
        ) {
            let mut from_us: Vec<_> = times.iter().map(|(from, _)| *from).collect();
            from_us.sort_unstable();
            let mut reach_us = 0;
            let mut orders = Vec::new();
            for (n, (from, (_, late))) in from_us.into_iter().zip(&times).enumerate() {
                reach_us = reach_us.max(from + late); // the keeper tells them in their order
                let mut order = arm(n % 5, 1, 2 + i64::try_from(n).unwrap());
                order.curve.as_mut().unwrap().power_limit_w += 100 * i32::try_from(n + 1).unwrap();
                orders.push((reach_us, from, n % 5, order));
            }
            let live = tell_with(&mut armed_world(7, Faults::default(), Some(trip(Case::C))), orders.clone());

            let mut disk: Vec<_> = orders.into_iter().map(|(_, from, home, order)| (from, home, order)).collect();
            for (from, home, order) in &live.in_force {
                for on_disk in disk.iter_mut().filter(|(_, h, o)| h == home && o.version == order.version) {
                    on_disk.0 = *from;
                }
            }
            disk.sort_by_key(|(from, home, order)| (*from, *home, order.version));
            let again = |trip| {
                let mut world = armed_world(7, Faults::default(), Some(trip));
                for (from_us, home, order) in disk.clone() {
                    world.hear(Decided::Order { home, from_us, order: Arc::new(order) });
                }
                let mut heard = Heard::default();
                while !world.advance(RUN_US * 3, &mut heard) {}
                heard
            };
            let late = again(trip(Case::C));
            prop_assert_eq!(&live.recordings, &late.recordings);
            prop_assert_eq!(&live.stored_j, &late.stored_j);
            // Even a run that came out a step longer would not be told twice.
            let stored = Trip { recorded_until_us: live.recordings[0].to_us - STEP_US, ..trip(Case::C) };
            prop_assert_eq!(&again(stored).recordings, &live.recordings[1..]);
        }
    }

    /// Homes 0 to 5: armed before the trip; armed, asked for more, taken over by the next award, or released in the
    /// middle; and asked for more when the grid was calm again.
    #[test]
    fn a_home_tells_only_what_it_did_under_the_order_it_names() {
        const MIDDLE: i64 = 20_000_000;
        const CALM: i64 = 125_000_000;
        let more = |home| {
            let mut order = arm(home, 1, 2);
            order.curve.as_mut().unwrap().power_limit_w = 5000;
            order
        };
        let mut next_award = arm(3, 1, 2);
        next_award.award_id = "award-2".into();
        let mut release = arm(4, 1, 2);
        release.kind = CommandKind::Release.into();
        let mut world = World::new(scenario(), 0, &[FULL_J; 6], Faults::default(), Some(trip(Case::B)));
        for home in [0, 2, 3, 4, 5] {
            let order = Arc::new(arm(home, 1, 1));
            world.hear(Decided::Order {
                home,
                from_us: 0,
                order,
            });
        }
        let orders = [
            (MIDDLE, 1, arm(1, 1, 1)),
            (MIDDLE, 2, more(2)),
            (MIDDLE, 3, next_award),
            (MIDDLE, 4, release),
            (CALM, 5, more(5)),
        ];
        let heard = tell_with(&mut world, orders.map(|(at, home, order)| (at, at, home, order)).into());
        let r = &heard.recordings[0];
        assert!(r.from_us < MIDDLE && r.to_us > CALM);

        let began = |home: usize| r.samples[r.since[home]].0;
        for home in [0, 3, 4, 5] {
            assert_eq!(began(home), r.from_us, "home {home}");
        }
        for home in [1, 2] {
            assert!(
                (MIDDLE..=MIDDLE + 150_000).contains(&began(home)),
                "home {home}: {}",
                began(home)
            );
        }
        let told: Vec<_> = r
            .acting
            .iter()
            .flatten()
            .map(|o| (o.award_id.as_str(), o.version))
            .collect();
        assert_eq!(
            told,
            [
                ("award-1", 1),
                ("award-1", 1),
                ("award-1", 2),
                ("award-1", 1),
                ("award-1", 1),
                ("award-1", 1)
            ]
        );
        // What dispatch will ask: did it do what the named order owed at these frequencies?
        for home in [0, 1, 2, 5] {
            let curve = home::curve(r.acting[home].as_ref().unwrap()).unwrap();
            let owed_j: i64 = r.samples[r.since[home]..]
                .windows(2)
                .map(|s| i64::from(curve.power_w(s[0].1) + curve.power_w(s[1].1)) * (s[1].0 - s[0].0) / 2)
                .sum::<i64>()
                / 1_000_000;
            for done_j in [r.logged_j[home], r.metered_j[home]] {
                assert!(
                    (done_j - owed_j).abs() * 20 < owed_j,
                    "home {home} did {done_j} J of {owed_j} J"
                );
            }
        }
    }

    #[test]
    fn an_order_acts_only_between_its_start_and_its_end() {
        let mut world = World::new(scenario(), 0, &[FULL_J], Faults::default(), None);
        let mut order = arm(0, 1, 1);
        (order.valid_from_us, order.until_us) = (2_000, 5_000);
        world.hear(Decided::Order {
            home: 0,
            from_us: 0,
            order: Arc::new(order),
        });
        let armed = [1_000, 2_000, 4_000, 5_000].map(|until| {
            world.advance(until, &mut Heard::default());
            world.status().armed
        });
        assert_eq!(armed, [0, 1, 1, 0]);
        let mut release = arm(0, 1, 2);
        release.kind = CommandKind::Release.into();
        world.hear(Decided::Order {
            home: 0,
            from_us: 0,
            order: Arc::new(arm(0, 1, 1)),
        });
        world.hear(Decided::Order {
            home: 0,
            from_us: 0,
            order: Arc::new(release),
        });
        world.advance(7_000, &mut Heard::default());
        assert_eq!(world.status().armed, 0);
    }

    #[test]
    fn wrong_curves_deliver_less_and_hold_the_right_order() {
        let faults = Faults {
            wrong_curve_share: 0.2,
            ..Faults::default()
        };
        let heard = tell(&mut armed_world(100, faults, Some(trip(Case::B))));
        let metered = &heard.recordings[0].metered_j;
        let most = *metered.iter().max().unwrap();
        let weak = metered.iter().filter(|j| **j * 10 < most * 7).count();
        assert_eq!(weak, 20, "{metered:?}");
        assert!(heard.recordings[0].acting.iter().all(Option::is_some));
    }

    #[test]
    fn a_skewed_device_is_ahead_and_the_others_are_not() {
        let faults = Faults {
            clock_skew_device: Some("home-00002".into()),
            ..Faults::default()
        };
        let mut heard = Heard::default();
        armed_world(2, faults, None).advance(STALE_US, &mut heard);
        for r in heard.readings {
            assert_eq!(r.at_us - r.sequence * 1000, if r.home == 1 { SKEW_US } else { 0 });
        }
    }
}
