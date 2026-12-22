# frozen_string_literal: true

require "json"
require "logger"
require "time"

# The statement of a home, made from what the other services publish.
module Members
  # One JSON object per line: LOG.warn(msg: "message rejected", topic: "grid.events.v1"). Libraries log plain text.
  LOG = Logger.new($stdout, level: :info, formatter: lambda { |level, at, _, line|
    fields = line.is_a?(Hash) ? line : { msg: line.to_s }
    "#{JSON.generate({ ts: at.utc.iso8601(3), level:, service: 'members', **fields })}\n"
  })
  $stdout.sync = true
end
