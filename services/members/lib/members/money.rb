# frozen_string_literal: true

require_relative "decimal"

module Members
  # A whole number of millionths. The only way money is added, compared or written in this service.
  class Money < Data.define(:micros, :currency)
    def +(other)
      raise ArgumentError, "cannot add #{other.currency} to #{currency}" if other.currency != currency

      with(micros: micros + other.micros)
    end

    def abs = with(micros: micros.abs)
    def zero? = micros.zero?
    def negative? = micros.negative?

    # The rounding rule is: none. All six digits are shown, so a column of amounts always adds up to its total.
    def digits = Decimal.exact(Rational(micros, 1_000_000), places: 6)
    def to_s = "#{digits} #{currency}"
  end
end
