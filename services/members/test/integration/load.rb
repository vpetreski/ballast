# frozen_string_literal: true

require "story"
require "integration/stack"

# Publishes what a full run publishes: one award, 10,000 homes, and as many events as asked for.
events = Integer(ARGV.fetch(0, "1"))
award = Story.award(award_id: "load", message_id: "load", awarded_w: 40_000_000)
ledger = Ledger.new(award)
homes = Array.new(10_000) { Story.home(format("load-%05d", it + 1), :delivered, 114_000 + (it % 900), owed: 115_000) }
grid_events = Array.new(events) { Story.grid_event("load-#{it}", at_us: it * 600_000_000) }
grid_events.each { ledger.settle(it.event_id, homes, at_us: it.closed_at_us) }

Stack.new.publish([award, *grid_events, *ledger.deliveries, *ledger.manifests, *ledger.postings])
puts "#{ledger.postings.size} postings and #{ledger.deliveries.size} deliveries published"
