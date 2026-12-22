# frozen_string_literal: true

module Members
  # The postings of one account in the order of island time. The ledger never changes a posting; it cancels one with a second.
  class Account
    # At the same moment, what was earned comes before what is taken from it.
    ORDER = { availability: 0, utilisation: 1, penalty: 2, fee: 3, reversal: 4 }.freeze # : Hash[kind, Integer]

    attr_reader :postings

    def initialize(postings, currency)
      @postings = postings.sort_by { [it.event_time_us, ORDER.fetch(it.kind), it.entry_id] }
      @currency = currency
      @cancelling = @postings.select(&:reversal?).to_h { [it.reverses_entry_id, it] }
    end

    def empty? = postings.empty?
    def total = sum(postings)
    def sum(some) = some.sum(Money.new(micros: 0, currency: @currency), &:money)

    # What counts today: neither cancelled nor a cancellation.
    def standing = postings.reject { it.reversal? || cancelled?(it) }

    # Each cancelled posting with the one that cancels it.
    def corrections = postings.select { cancelled?(it) }.map { [it, @cancelling.fetch(it.entry_id)] }

    def cancelled?(posting) = !posting.reversal? && @cancelling.key?(posting.entry_id)

    # Topics keep no order between two postings, so a cancellation can overtake what it cancels.
    def early = @cancelling.values.reject { |reversal| postings.any? { it.entry_id == reversal.reverses_entry_id } }

    # The same account, split by what the money is for: { [award_id, event_id] => account }.
    def by_reason = postings.group_by(&:reason).transform_values { Account.new(it, @currency) }

    # Nothing booked, in the same currency.
    def none = Account.new([], @currency)
  end
end
