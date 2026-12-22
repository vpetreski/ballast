use crate::{STEP_S, STEP_US, Scenario, steps};

/// One aggregated machine: the swing equation, the remaining plant's governor, load that eases with frequency, and the
/// relays that cut customers off.
///
/// With `f` the distance from nominal in Hz and `S` the demand in MW, the equations are
///
/// ```text
/// df/dt = f0 / (2 H S) * (homes + plant + spare + cut - lost - D S f)
/// dP/dt = (clamp(-f / (f0 R) * rating, -footroom, headroom) - P) / T
/// ```
///
/// integrated together by the midpoint rule, with the homes' power held constant inside a step.
#[derive(Clone, Debug)]
pub struct Grid {
    s: Scenario,
    /// Steps since the run began.
    step: u64,
    trip_step: u64,
    relay_steps: u64,
    deviation_hz: f64,
    plant_mw: f64,
    cut_mw: f64,
    /// The next shedding stage, and for how many steps its threshold has been crossed.
    stage: usize,
    crossed: u64,
}

impl Grid {
    /// A grid in balance at nominal frequency.
    #[must_use]
    pub fn new(s: Scenario) -> Self {
        Self {
            trip_step: steps(s.trip.at_s),
            relay_steps: steps(s.shedding.relay_delay_s),
            s,
            step: 0,
            deviation_hz: 0.0,
            plant_mw: 0.0,
            cut_mw: 0.0,
            stage: 0,
            crossed: 0,
        }
    }

    /// Advances one step with the homes exporting `homes_mw`.
    pub fn step(&mut self, homes_mw: f64) {
        self.watch_relays();
        let imposed = homes_mw + self.cut_mw + self.imbalance_mw();
        let (f, p) = (self.deviation_hz, self.plant_mw);
        let (df, dp) = self.rates(f, p, imposed);
        let (df, dp) = self.rates(f + df * STEP_S / 2.0, p + dp * STEP_S / 2.0, imposed);
        self.deviation_hz = f + df * STEP_S;
        self.plant_mw = p + dp * STEP_S;
        self.step += 1;
    }

    /// The lost unit and the replacement plant that ramps in for it, taken at the middle of the step.
    #[allow(clippy::cast_precision_loss)] // a run is a few hundred thousand steps
    fn imbalance_mw(&self) -> f64 {
        let Some(since) = self.step.checked_sub(self.trip_step) else {
            return 0.0;
        };
        let since_s = (since as f64 + 0.5) * STEP_S;
        let ramped = ((since_s - self.s.recovery.start_s) / self.s.recovery.ramp_s).clamp(0.0, 1.0);
        self.s.trip.lost_mw * (ramped - 1.0)
    }

    fn rates(&self, deviation_hz: f64, plant_mw: f64, imposed_mw: f64) -> (f64, f64) {
        let (g, gov) = (&self.s.grid, &self.s.governor);
        let relief = g.load_damping_per_hz * g.demand_mw * deviation_hz;
        let swing = (imposed_mw + plant_mw - relief) * g.nominal_hz / (2.0 * g.inertia_s * g.demand_mw);
        let asked = -deviation_hz / (g.nominal_hz * gov.droop) * gov.rating_mw;
        (
            swing,
            (asked.clamp(-gov.footroom_mw, gov.headroom_mw) - plant_mw) / gov.time_constant_s,
        )
    }

    /// The stages form one ladder: the next one starts counting only after the one before it has fired.
    fn watch_relays(&mut self) {
        let shed = &self.s.shedding;
        let Some(threshold) = shed.stages_hz.get(self.stage) else {
            return;
        };
        if self.s.grid.nominal_hz + self.deviation_hz > *threshold {
            self.crossed = 0;
        } else if self.crossed < self.relay_steps {
            self.crossed += 1;
        } else {
            self.cut_mw += shed.stage_share[self.stage] * self.s.grid.demand_mw;
            self.stage += 1;
            self.crossed = 0;
        }
    }

    /// Frequency now, in Hz.
    #[must_use]
    pub fn frequency_hz(&self) -> f64 {
        self.s.grid.nominal_hz + self.deviation_hz
    }

    /// Demand disconnected so far, in MW.
    #[must_use]
    pub fn cut_mw(&self) -> f64 {
        self.cut_mw
    }

    /// Time since the run began.
    #[must_use]
    pub fn elapsed_us(&self) -> i64 {
        i64::try_from(self.step).unwrap_or(i64::MAX).saturating_mul(STEP_US)
    }
}
