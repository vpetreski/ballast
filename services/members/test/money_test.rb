# frozen_string_literal: true

require_relative "support"

class MoneyTest < Minitest::Test
  Money = Members::Money
  Decimal = Members::Decimal

  def test_all_six_digits_are_shown
    { 0 => "0.000000", 1 => "0.000001", -1 => "−0.000001", 192_000 => "0.192000", 1_234_567_891_234 => "1,234,567.891234",
      999_999_999 => "999.999999", -1_000_000_000 => "−1,000.000000" }.each do |micros, text|
      assert_equal "#{text} ISL", Money.new(micros:, currency: "ISL").to_s
    end
  end

  def test_what_is_written_adds_up_to_the_written_total
    random = Random.new(1)
    1_000.times do
      column = Array.new(random.rand(1..20)) { Money.new(micros: random.rand((-(2**62))..(2**62)), currency: "ISL") }
      total = column.sum(Money.new(micros: 0, currency: "ISL"))

      assert_equal(read(total.digits), column.sum { read(it.digits) })
    end
  end

  def test_two_currencies_are_never_added
    assert_raises(ArgumentError) { Money.new(micros: 1, currency: "ISL") + Money.new(micros: 1, currency: "EUR") }
  end

  def test_other_numbers_are_exact_or_refused
    assert_equal "200", Decimal.exact(200)
    assert_equal "163.025", Decimal.exact(Rational(163_025, 1000))
    assert_equal "0.10", Decimal.exact(1r / 10, places: 2)
    assert_equal "0.012345678", Decimal.exact(Rational(12_345_678, 1_000_000_000), places: 2)
    assert_raises(ArgumentError) { Decimal.exact(1r / 3) }
    assert Decimal.finite?(Rational(7, 40))
    refute Decimal.finite?(Rational(1, 60))
  end

  private

  def read(text) = Rational(text.delete(",").tr("−", "-"))
end
