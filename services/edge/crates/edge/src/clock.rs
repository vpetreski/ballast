//! The only place that reads a clock.

use std::time::{Instant, SystemTime, UNIX_EPOCH};

use serde::{Deserialize, Serialize};

/// Microseconds since the Unix epoch, by the wall clock.
pub fn wall_us() -> i64 {
    #[allow(clippy::disallowed_methods)]
    let since = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default();
    i64::try_from(since.as_micros()).unwrap_or(i64::MAX)
}

/// For measuring how long something took.
pub fn stopwatch() -> Instant {
    #[allow(clippy::disallowed_methods)]
    Instant::now()
}

pub fn timestamp(wall_us: i64) -> prost_types::Timestamp {
    let nanos = i32::try_from(wall_us.rem_euclid(1_000_000) * 1000).unwrap_or_default();
    prost_types::Timestamp {
        seconds: wall_us.div_euclid(1_000_000),
        nanos,
    }
}

/// Where scenario time stands and how fast it runs: `sim.clock.v1`.
#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct Anchor {
    pub wall_us: i64,
    pub scenario_us: i64,
    pub speed_milli: i64,
    pub revision: i64,
}

impl Anchor {
    pub const REAL_TIME: i64 = 1000;

    pub fn first(wall_us: i64) -> Self {
        Self {
            wall_us,
            scenario_us: 0,
            speed_milli: Self::REAL_TIME,
            revision: 1,
        }
    }

    /// Scenario time at a wall-clock moment.
    pub fn at(&self, wall_us: i64) -> i64 {
        let passed = i128::from(wall_us - self.wall_us) * i128::from(self.speed_milli) / 1000;
        self.scenario_us + i64::try_from(passed).unwrap_or(i64::MAX / 2)
    }

    /// The same timeline at another speed from this moment on. Unchanged if it already runs at that speed.
    pub fn at_speed(self, speed_milli: i64, wall_us: i64) -> Self {
        if speed_milli == self.speed_milli {
            return self;
        }
        Self {
            wall_us,
            scenario_us: self.at(wall_us),
            speed_milli,
            revision: self.revision + 1,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_new_speed_continues_the_same_timeline() {
        let first = Anchor::first(1_000_000);
        assert_eq!(first.at(3_000_000), 2_000_000);
        let fast = first.at_speed(10_000, 3_000_000);
        assert_eq!((fast.scenario_us, fast.revision), (2_000_000, 2));
        assert_eq!(fast.at(3_500_000), 7_000_000);
        assert_eq!(fast.at_speed(10_000, 9_000_000), fast);
    }
}
