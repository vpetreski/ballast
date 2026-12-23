# frozen_string_literal: true

require_relative "calculation"

module Members
  # The ledger's published rules, seen from one home (services/ledger/README.md). Nothing is paid from here. The statement
  # uses these only to show how an amount came about, and only when the result is the amount that was booked.
  module Tariff
    FEE_PERCENT = 10
    SHORTFALL_PERCENT = 150
    JOULES_PER_KWH = 3_600_000
    US_PER_HOUR = 3_600_000_000

    module_function

    # Paid is what was sold, as far as homes had confirmed it.
    def standing_ready(award, armed_w, homes)
      Calculation.of(
        award.currency,
        Factor.times(Rational([award.awarded_w, armed_w].min, 1000), "kW"),
        Factor.over(homes, homes == 1 ? "home" : "homes"),
        *hours(award.period_end_us - award.period_start_us),
        Factor.price(Rational(award.availability_micros_per_mw_h, 1_000_000_000), "#{award.currency} per kW and hour")
      )
    end

    def energy(award, joules, *factors)
      Calculation.of(
        award.currency,
        Factor.times(joules, "J"),
        Factor.over(JOULES_PER_KWH, "J per kWh"),
        Factor.price(Rational(award.utilisation_micros_per_mwh, 1_000_000_000), "#{award.currency} per kWh"),
        *factors
      )
    end

    def shortfall(award, joules) = energy(award, joules, Factor.percent(SHORTFALL_PERCENT))
    def fee(earned) = Calculation.of(earned.currency, Factor.percent(FEE_PERCENT), Factor.money(earned))
    def taken_back(earned) = Calculation.of(earned.currency, Factor.money(earned))

    def hours(microseconds)
      hours = Rational(microseconds, US_PER_HOUR)
      return [Factor.times(hours, "h")] if Decimal.finite?(hours)

      [Factor.times(Rational(microseconds, 1_000_000), "s"), Factor.over(3600, "s per hour")]
    end
  end
end
