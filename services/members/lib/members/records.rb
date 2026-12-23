# frozen_string_literal: true

require_relative "money"

module Members
  # Records: what other services told us, after the decoder has checked it.

  # One side of a ledger entry.
  class Posting < Data.define(:posting_id, :entry_id, :account_id, :kind, :money, :award_id, :event_id, :reverses_entry_id,
                              :event_time_us)
    # What the money is for: an event, or standing ready.
    def reason = [award_id, event_id]
    def reversal? = kind == :reversal
    def earning? = %i[availability utilisation].include?(kind)

    # A fee, or a payment for standing ready that is taken back, cannot exist without the earning it is a part of.
    def follows_earning? = kind == :fee || (kind == :penalty && event_id.nil?)
  end

  # What the operator bought for a period, and the two prices.
  class Award < Data.define(:message_id, :award_id, :period_start_us, :period_end_us, :awarded_w, :availability_micros_per_mw_h,
                            :utilisation_micros_per_mwh, :currency)
  end

  # The verdict on one home for one event.
  class Delivery < Data.define(:message_id, :event_id, :award_id, :device_id, :from_us, :to_us, :owed_j, :evidence_j, :metered_j,
                               :accepted_j, :verdict)
    def reason = [award_id, event_id]
    def disputed? = verdict == :disputed
    def missing_j = verdict == :short ? [owed_j - accepted_j, 0].max : 0

    # A disputed home is weighed by its meter, up to 5 % above what was owed: a battery can exaggerate its own record,
    # not its meter.
    def paid_j = disputed? ? [metered_j, owed_j * 105 / 100].min : accepted_j
  end

  # What the homes had confirmed when an event began. The rest of the message is for the ledger.
  class Manifest < Data.define(:message_id, :event_id, :award_id, :armed_w)
  end

  # The moment the grid needed help.
  class GridEvent < Data.define(:event_id, :opened_at_us, :closed_at_us, :nadir_uhz)
    def closed? = !closed_at_us.nil?
  end
end
