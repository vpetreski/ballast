# frozen_string_literal: true

require_relative "decimal"
require_relative "money"

module Members
  # A sum the reader can repeat: "200 kW ÷ 50 homes × 4 h × 0.012 ISL per kW and hour". It keeps exact fractions, and its
  # result is cut after the sixth digit.
  class Calculation < Data.define(:currency, :factors)
    def self.of(currency, *factors) = new(currency:, factors:)

    def result
      product = factors.reduce(1r) { |sum, factor| factor.divides ? sum / factor.number : sum * factor.number }
      Money.new(micros: (product * 1_000_000).floor, currency:)
    end

    # The ledger rounds the amount of the whole fleet and then shares it out so that the parts add up to it. That moves
    # one home's part by a millionth at most.
    def explains?(money)
      money.currency == currency && (money.micros.abs - result.micros).abs <= 1
    end

    def to_s
      factors.each_with_index.map do |factor, index|
        next factor.text if index.zero?

        "#{factor.divides ? '÷' : '×'} #{factor.text}"
      end.join(" ")
    end
  end

  # One number of a calculation, as it is written and as it counts.
  class Factor < Data.define(:number, :text, :divides)
    def self.times(number, unit) = new(number: number.to_r, text: "#{Decimal.exact(number)} #{unit}", divides: false)
    def self.over(number, unit) = times(number, unit).with(divides: true)
    def self.percent(number) = new(number: Rational(number, 100), text: "#{number} %", divides: false)
    def self.price(number, unit) = new(number:, text: "#{Decimal.exact(number, places: 2)} #{unit}", divides: false)
    def self.money(money) = new(number: Rational(money.micros.abs, 1_000_000), text: money.abs.to_s, divides: false)
  end
end
