# frozen_string_literal: true

module Members
  # Island time in words. It counts microseconds since the scenario began and has no calendar date.
  module IslandTime
    SECOND = 1_000_000
    DAY = 86_400 * SECOND

    module_function

    def moment(at_us) = "day #{day(at_us)}, #{clock(at_us)}"

    def span(from_us, to_us)
      last = day(from_us) == day(to_us) ? clock(to_us) : moment(to_us)
      "#{moment(from_us)} to #{last}"
    end

    # The two largest units: "3 h 11 min", "1 min 21 s", "4 h".
    def duration(microseconds)
      seconds = microseconds / SECOND
      parts = { "h" => seconds / 3600, "min" => seconds / 60 % 60, "s" => seconds % 60 }
      largest = parts.drop_while { |_, count| count.zero? }.first(2).reject { |_, count| count.zero? }
      largest.empty? ? "less than a second" : largest.map { |unit, count| "#{count} #{unit}" }.join(" ")
    end

    def day(at_us) = (at_us / DAY) + 1

    def clock(at_us)
      seconds = at_us % DAY / SECOND
      format("%02d:%02d:%02d", seconds / 3600, seconds / 60 % 60, seconds % 60)
    end
  end
end
