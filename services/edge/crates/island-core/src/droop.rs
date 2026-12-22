/// The response a battery owes to a frequency. Integers in, integers out: device, dispatcher and auditor must agree on
/// every watt, so no float takes part. Mirrors `dispatch.v1.DroopCurve`; proven by `conformance/vectors/droop.json`.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct DroopCurve {
    /// The frequency at which nothing is owed.
    pub nominal_uhz: i64,
    /// Nothing is owed while the frequency is at most this far below nominal.
    pub deadband_uhz: i64,
    /// The full limit is owed from this far below nominal.
    pub full_at_uhz: i64,
    /// The most this battery may be asked for.
    pub power_limit_w: i32,
}

impl DroopCurve {
    /// Whether the curve describes a line at all: a slope that rises, and a limit that is a real amount of power.
    #[must_use]
    pub const fn is_valid(&self) -> bool {
        self.nominal_uhz > 0 && 0 <= self.deadband_uhz && self.deadband_uhz < self.full_at_uhz && self.power_limit_w > 0
    }

    /// Watts owed at `frequency_uhz`, rounded down. An invalid curve owes nothing.
    #[must_use]
    pub fn power_w(&self, frequency_uhz: i64) -> i32 {
        if !self.is_valid() {
            return 0;
        }
        let span = i128::from(self.full_at_uhz) - i128::from(self.deadband_uhz);
        let past_deadband = i128::from(self.nominal_uhz) - i128::from(self.deadband_uhz) - i128::from(frequency_uhz);
        let owed = i128::from(self.power_limit_w) * past_deadband.clamp(0, span) / span;
        i32::try_from(owed).unwrap_or(self.power_limit_w)
    }
}
