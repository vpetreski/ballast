# frozen_string_literal: true

require_relative "account"
require_relative "section"

module Members
  # Everything one home is told about its money. A pure function of the rows it is given: same rows, same statement.
  class Statement
    # What was sold for a period, and the events in it.
    class Period < Data.define(:ready, :events)
      def sections = [ready, *events]
      def award = ready.award
      def complete? = sections.all?(&:complete?) && (ready.earned? || unpaid?)

      # Nothing is owed for standing ready, or we do not know the price.
      def unpaid?
        award = self.award
        award.nil? || Tariff.standing_ready(award, ready.armed_w || award.awarded_w, 1).result.zero?
      end
    end

    attr_reader :device_id, :paid, :held

    # shares: how many homes shared an entry, for the entries that are here in full.
    def initialize(device_id:, postings:, awards: [], deliveries: [], manifests: [], grid_events: [], shares: {})
      @device_id = device_id
      own, other = postings.partition { it.account_id == "member:#{device_id}" }
      currency = postings.map { it.money.currency }.first || "" # nothing booked, nothing to name
      @paid = Account.new(own, currency)
      @held = Account.new(other, currency)
      @awards = awards.group_by(&:award_id)
      @deliveries = deliveries.group_by(&:event_id)
      @manifests = manifests.group_by(&:award_id)
      @grid_events = grid_events.to_h { [it.event_id, it] }
      @shares = shares
    end

    def empty? = paid.empty? && held.empty?
    def total = paid.total
    def complete? = periods.all?(&:complete?)

    # In the order of time. The payment for standing ready comes before the events of its period.
    def periods
      @periods ||= sections.keys.group_by(&:first).map do |award_id, reasons|
        events = reasons.select(&:last).map { sections.fetch(it) }
        Period.new(ready: sections.fetch([award_id, nil]), events: events.sort_by { [it.began_us, it.event_id] })
      end.sort_by { [it.award&.period_start_us || it.ready.began_us, it.award&.award_id.to_s] }
    end

    def to_h
      {
        device_id:, currency: total.currency, total_micros: total.micros, complete: complete?,
        lines: lines(paid), held: { total_micros: held.total.micros, lines: lines(held) }
      }
    end

    private

    # What this home has to do with: { [award_id, event_id] => section }, and [award_id, nil] for standing ready.
    def sections
      @sections ||= begin
        paid_for = paid.by_reason
        held_for = held.by_reason
        told = @deliveries.values.flatten.map(&:reason)
        (told + paid_for.keys + held_for.keys).flat_map { [[it.first, nil], it] }.uniq.to_h do |reason|
          [reason, section(reason, paid_for.fetch(reason, paid.none), held_for.fetch(reason, held.none))]
        end
      end
    end

    def section(reason, paid, held)
      award_id, event_id = reason
      Section.new(paid:, held:, awards: @awards.fetch(award_id, []), deliveries: @deliveries.fetch(event_id, []),
                  manifests: @manifests.fetch(award_id, []), grid_event: @grid_events[event_id], shares: @shares)
    end

    def lines(account)
      account.postings.map do |posting|
        calculation = sections.fetch(posting.reason).calculation(posting)
        posting.to_h.except(:account_id, :money).merge(
          kind: posting.kind.to_s.upcase, amount_micros: posting.money.micros, cancelled: account.cancelled?(posting),
          calculation: calculation&.to_s
        )
      end
    end
  end
end
