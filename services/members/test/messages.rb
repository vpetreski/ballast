# frozen_string_literal: true

require "members/decoder"

# Records as the other services would publish them.
module Messages
  TOPICS = { Members::Posting => "ledger.postings.v1", Members::Delivery => "delivery.verified.v1",
             Members::Manifest => "delivery.manifest.v1",
             Members::GridEvent => "grid.events.v1", Members::Award => "market.awards.v1" }.freeze

  module_function

  def topic(record) = TOPICS.fetch(record.class)
  def encode(record) = message(record).then { it.class.encode(it) }

  def key(record)
    case record
    in Members::Posting then "#{record.account_id}/#{record.posting_id}"
    in Members::Delivery then record.device_id
    in Members::Manifest then record.event_id
    in Members::GridEvent then "grid"
    in Members::Award then record.award_id
    end
  end

  def message(record)
    case record
    in Members::Posting then posting(record)
    in Members::Delivery then delivery(record)
    in Members::Manifest then manifest(record)
    in Members::GridEvent then grid_event(record)
    in Members::Award then award(record)
    end
  end

  def posting(record)
    fields = record.to_h.except(:money, :event_time_us).compact
    fields.update(kind: :"POSTING_KIND_#{record.kind.upcase}", amount_micros: record.money.micros,
                  currency: record.money.currency)
    Ballast::Ledger::V1::Posting.new(meta: meta(record.posting_id, record.event_time_us), **fields)
  end

  def delivery(record)
    fields = record.to_h.except(:message_id)
    fields[:verdict] = :"DELIVERY_VERDICT_#{record.verdict.upcase}"
    Ballast::Dispatch::V1::DeliveryVerified.new(meta: meta(record.message_id, record.to_us), district_id: "district-01", **fields)
  end

  def manifest(record)
    Ballast::Dispatch::V1::DeliveryManifest.new(meta: meta(record.message_id, 0), **record.to_h.except(:message_id))
  end

  def grid_event(record)
    phase = record.closed? ? :GRID_EVENT_PHASE_CLOSED : :GRID_EVENT_PHASE_OPENED
    meta = meta("#{record.event_id}-#{phase}", record.opened_at_us)
    Ballast::Grid::V1::GridEvent.new(meta:, kind: :GRID_EVENT_KIND_UNDERFREQUENCY, phase:, **record.to_h.compact)
  end

  def award(record)
    names = { availability_micros_per_mw_h: :availability_price_micros_per_mw_h,
              utilisation_micros_per_mwh: :utilisation_price_micros_per_mwh }
    fields = record.to_h.except(:message_id).transform_keys(names)
    Ballast::Market::V1::Award.new(meta: meta(record.message_id, record.period_start_us), **fields)
  end

  def meta(message_id, event_time_us) = Ballast::Common::V1::Meta.new(message_id:, event_time_us:, producer: "test")
end
