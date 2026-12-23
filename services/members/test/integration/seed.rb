# frozen_string_literal: true

require "story"
require "integration/stack"

# What the browser tests look at: one home for each thing a statement can say.
award = Story.award(award_id: "browser", message_id: "browser", awarded_w: 20_000)
ledger = Ledger.new(award)
trip = Story.grid_event("browser-trip", at_us: 5_000_000)
dip = Story.grid_event("browser-dip", at_us: 2 * Story::HOUR).with(nadir_uhz: 49_781_000)

delivered = Story.home("delivered", :delivered, 114_700, owed: 115_020, evidence: 114_760)
short = Story.home("short", :short, 40_100, owed: 115_020)
absent = Story.home("absent", :absent, 0, owed: 0)
disputed = Story.home("disputed", :disputed, 0, owed: 115_020, evidence: 171_300, metered: 70_400)
corrected = Story.home("corrected", :disputed, 0, owed: 115_020, evidence: 115_000, metered: 91_000)

homes = [delivered, short, absent, disputed]
ledger.settle(trip.event_id, [*homes, corrected], at_us: trip.closed_at_us)
ledger.settle(trip.event_id, [*homes, corrected.with(verdict: :delivered, accepted: 115_000, metered: 115_000)],
              at_us: trip.closed_at_us + Story::HOUR)
quiet = [*homes, corrected].map { Story.home(it.device, :delivered, 50_300, owed: 50_400) }
ledger.settle(dip.event_id, quiet, at_us: dip.closed_at_us)

# And one whose fee has not arrived.
late = Ledger.new(award.with(award_id: "browser-late", message_id: "browser-late"))
late.settle("browser-late", [Story.home("unfinished", :delivered, 114_700, owed: 115_020)], at_us: trip.closed_at_us)
arrived = late.postings.reject { it.kind == :fee && it.event_id }

Stack.new.publish([award, trip, dip, *ledger.deliveries, *ledger.manifests, *ledger.postings,
                   award.with(award_id: "browser-late", message_id: "browser-late"), *late.deliveries, *late.manifests, *arrived])
