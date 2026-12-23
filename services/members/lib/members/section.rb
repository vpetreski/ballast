# frozen_string_literal: true

require_relative "tariff"

module Members
  # An amount that must be booked, given what we know.
  class Due < Data.define(:account, :kind, :calculation)
    # Dividing an amount among the homes can take a millionth away, so less than two are not missed.
    def booked? = calculation.result.micros < 2 || account.standing.any? { it.kind == kind }
  end

  # One reason for being paid: standing ready for a period, or one event. It holds everything known about it and tells how
  # each amount came about. A correction leaves several versions of an award, a delivery or a manifest; the newest is last.
  class Section
    attr_reader :paid, :held, :grid_event

    def initialize(paid:, held:, awards:, deliveries:, manifests:, grid_event:, shares:)
      @paid = paid
      @held = held
      @awards = awards
      @deliveries = deliveries
      @manifests = manifests
      @grid_event = grid_event
      @shares = shares
    end

    def award = @awards.last
    def delivery = @deliveries.last
    def event_id = delivery&.event_id || postings.first&.event_id
    def began_us = grid_event&.opened_at_us || delivery&.from_us || postings.map(&:event_time_us).min || 0
    def postings = paid.postings + held.postings

    # The least power that stood ready in any event of the award: what the ledger pays standing ready on. Nil until a manifest
    # is here.
    def armed_w = @manifests.to_h { [it.event_id, it.armed_w] }.values.min

    # How many homes shared the payment that this posting is a part of. Nil until every part of it is here.
    def homes(posting) = @shares[posting.entry_id]

    # Nil when nothing we know leads to the booked amount. A calculation that does not fit is never shown.
    def calculation(posting)
      candidates(posting)
        .select { it.explains?(posting.money) }
        .min_by { (it.result.micros - posting.money.micros.abs).abs }
    end

    # False while something that must follow from what we know is not booked, or has not arrived.
    def complete?
      paid.early.empty? && held.early.empty? && (earned? || paid.standing.none?(&:follows_earning?)) && dues.all?(&:booked?)
    end

    def earned? = (paid.standing + held.standing).any?(&:earning?)

    private

    # Newest first, so that of two equally good explanations the current one wins.
    def candidates(posting)
      case posting.kind
      when :availability then readiness(homes(posting))
      when :utilisation then energies.map { |award, delivery| Tariff.energy(award, delivery.paid_j) }
      when :fee then earnings(posting).map { Tariff.fee(it.money) }
      when :penalty
        return earnings(posting).map { Tariff.taken_back(it.money) } unless posting.event_id

        energies.map { |award, delivery| Tariff.shortfall(award, delivery.missing_j) }
      else []
      end
    end

    # An amount that was booked before the last event can only be explained by what was known then.
    def readiness(homes)
      armed = [armed_w, *@manifests.map(&:armed_w)].compact.uniq
      homes ? awards.product(armed).map { |award, watts| Tariff.standing_ready(award, watts, homes) } : []
    end

    def awards = @awards.reverse
    def energies = awards.product(@deliveries.reverse)
    def earnings(posting) = paid.postings.select(&:earning?).sort_by { paid.cancelled?(it) == paid.cancelled?(posting) ? 0 : 1 }

    def dues
      award = self.award
      delivery = self.delivery
      fees = paid.standing.select { it.earning? && !taken_back? }.map { due(paid, :fee, Tariff.fee(it.money)) }
      return fees unless award && delivery

      fees + [due(delivery.disputed? ? held : paid, :utilisation, Tariff.energy(award, delivery.paid_j)),
              due(paid, :penalty, Tariff.shortfall(award, delivery.missing_j))]
    end

    def due(account, kind, calculation) = Due.new(account:, kind:, calculation:)
    def taken_back? = paid.standing.any? { it.kind == :penalty && it.event_id.nil? }
  end
end
