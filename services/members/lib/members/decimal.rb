# frozen_string_literal: true

module Members
  # Writes numbers for people without changing them: never a float, never a rounded digit.
  module Decimal
    module_function

    # 1234.5 => "1,234.5". With places: 6 => "1,234.500000". The exact value, or an error if its digits never end.
    def exact(number, places: 0)
      value = number.to_r
      places += 1 until (value * (10**places)).denominator == 1 || places > 30
      raise ArgumentError, "#{number} has no last digit" if places > 30

      scale = 10**places # : Integer
      whole, fraction = (value.numerator.abs * scale / value.denominator).divmod(scale)
      text = whole.to_s.gsub(/(?<=\d)(?=(\d{3})+\z)/, ",")
      text += ".#{fraction.to_s.rjust(places, '0')}" if places.positive?
      value.negative? ? "−#{text}" : text
    end

    def finite?(number)
      rest = number.to_r.denominator
      [2, 5].each { |factor| rest /= factor while (rest % factor).zero? }
      rest == 1
    end
  end
end
