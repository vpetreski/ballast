# frozen_string_literal: true

module Members
  # The only place that reads a clock. Statements never ask for the time: every moment in them came with a message.
  module Clock
    # Seconds that only ever grow, for timeouts.
    def self.monotonic = Process.clock_gettime(Process::CLOCK_MONOTONIC)
  end
end
