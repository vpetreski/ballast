use alloc::vec::Vec;

use crate::{DroopCurve, STEP_S};

/// Many batteries behind their inverters, stepped together.
///
/// One array per quantity, so that a step is one pass over flat memory. Homes that hold the same curve share its
/// integer division: a step computes each distinct curve once and every home then looks its answer up.
#[derive(Clone, Debug)]
pub struct Fleet {
    /// Share of the gap to the target that an inverter closes in one step.
    approach: f64,
    /// Distinct curves; `None` first, for a home that holds no order.
    curves: Vec<Option<DroopCurve>>,
    owed_w: Vec<f64>,
    curve_of: Vec<u32>,
    power_w: Vec<f64>,
    /// Energy that may be sold. The household's part is not in here, so no sequence of orders can reach it.
    sellable_j: Vec<f64>,
    kept_j: Vec<f64>,
    /// What each battery's own controller has counted, in whole watts per millisecond.
    logged_mj: Vec<i64>,
}

impl Fleet {
    /// An empty fleet whose inverters follow their target with a first-order lag.
    #[must_use]
    pub fn new(inverter_lag_s: f64) -> Self {
        Self {
            approach: 1.0 - decay(STEP_S / inverter_lag_s),
            curves: alloc::vec![None],
            owed_w: alloc::vec![0.0],
            curve_of: Vec::new(),
            power_w: Vec::new(),
            sellable_j: Vec::new(),
            kept_j: Vec::new(),
            logged_mj: Vec::new(),
        }
    }

    /// Adds a home at rest and returns its index. A battery already below the floor keeps what it has and sells nothing.
    pub fn add(&mut self, stored_j: f64, household_floor_j: f64) -> usize {
        let kept = stored_j.min(household_floor_j);
        self.curve_of.push(0);
        self.power_w.push(0.0);
        self.sellable_j.push(stored_j - kept);
        self.kept_j.push(kept);
        self.logged_mj.push(0);
        self.power_w.len() - 1
    }

    /// Gives a home the curve to follow from the next step on, or none.
    pub fn set_curve(&mut self, home: usize, curve: Option<DroopCurve>) {
        let known = self.curves.iter().position(|c| *c == curve).unwrap_or_else(|| {
            self.curves.push(curve);
            self.owed_w.push(0.0);
            self.curves.len() - 1
        });
        self.curve_of[home] = u32::try_from(known).unwrap_or(0);
    }

    /// Moves every home one step at the frequency it believes in, and returns the watts they export together.
    pub fn step(&mut self, frequency_uhz: i64) -> f64 {
        for (owed, curve) in self.owed_w.iter_mut().zip(&self.curves) {
            *owed = curve.map_or(0.0, |c| f64::from(c.power_w(frequency_uhz)));
        }
        let homes = self
            .power_w
            .iter_mut()
            .zip(&mut self.sellable_j)
            .zip(&mut self.logged_mj)
            .zip(&self.curve_of);
        let mut total = 0.0;
        for (((power, sellable), logged), curve) in homes {
            let wanted = *power + (self.owed_w[*curve as usize] - *power) * self.approach;
            // Below a milliwatt the inverter is off; otherwise the tail decays into subnormal floats, which are slow.
            let wanted = if wanted < 1e-3 { 0.0 } else { wanted };
            // The inverter's lag must not drain the household after the target is already zero.
            *power = wanted.min(*sellable / STEP_S);
            *sellable = (*sellable - *power * STEP_S).max(0.0);
            #[allow(clippy::cast_possible_truncation)] // whole watts are what the controller counts
            {
                *logged += *power as i64;
            }
            total += *power;
        }
        total
    }

    /// Number of homes.
    #[must_use]
    pub fn len(&self) -> usize {
        self.power_w.len()
    }

    /// Whether there are no homes.
    #[must_use]
    pub fn is_empty(&self) -> bool {
        self.power_w.is_empty()
    }

    /// What a home exports now, in watts.
    #[must_use]
    pub fn power_w(&self, home: usize) -> f64 {
        self.power_w[home]
    }

    /// What a battery holds now, in joules, the household's part included.
    #[must_use]
    pub fn stored_j(&self, home: usize) -> f64 {
        self.kept_j[home] + self.sellable_j[home]
    }

    /// What the battery's own controller has counted as exported, in millijoules.
    #[must_use]
    pub fn logged_mj(&self, home: usize) -> i64 {
        self.logged_mj[home]
    }
}

/// `exp(-x)` for a small non-negative step, by its series: `core` has no `exp`. Exact to the last bits below x = 0.1.
fn decay(x: f64) -> f64 {
    let mut term = 1.0;
    let mut sum = 1.0;
    for n in 1..16 {
        term *= -x / f64::from(n);
        sum += term;
    }
    sum
}
