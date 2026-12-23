# frozen_string_literal: true

require "ballast/dispatch/v1/dispatch_pb"
require "ballast/grid/v1/grid_pb"
require "ballast/ledger/v1/ledger_pb"
require "ballast/market/v1/market_pb"

require_relative "records"

module Members
  # A message that can never be used, with the reason.
  class Unusable < StandardError; end

  # From bytes to records. What leaves here can be stored: PostgreSQL has no reason to refuse it.
  module Decoder
    ID = /\A[A-Za-z0-9_.-]{1,100}\z/
    # "<entry>:<account>": the ledger puts several ids into one.
    LONG_ID = /\A[A-Za-z0-9_.:-]{1,400}\z/
    ACCOUNT = /\A(operator|platform|(member|held):[A-Za-z0-9_.-]{1,100})\z/
    CURRENCY = /\A[A-Z]{3}\z/

    MESSAGES = {
      "ledger.postings.v1" => Ballast::Ledger::V1::Posting,
      "delivery.verified.v1" => Ballast::Dispatch::V1::DeliveryVerified,
      "delivery.manifest.v1" => Ballast::Dispatch::V1::DeliveryManifest,
      "grid.events.v1" => Ballast::Grid::V1::GridEvent,
      "market.awards.v1" => Ballast::Market::V1::Award
    }.freeze
    TOPICS = MESSAGES.keys.freeze

    class << self
      def decode(topic, payload)
        raise Unusable, "the message is empty" if payload.nil?

        case message = MESSAGES.fetch(topic).decode(payload)
        in Ballast::Ledger::V1::Posting then posting(message)
        in Ballast::Dispatch::V1::DeliveryVerified then delivery(message)
        in Ballast::Dispatch::V1::DeliveryManifest then manifest(message)
        in Ballast::Grid::V1::GridEvent then grid_event(message)
        in Ballast::Market::V1::Award then award(message)
        end
      rescue Google::Protobuf::ParseError
        raise Unusable, "not a protobuf message of this topic"
      end

      private

      def posting(message)
        kind = name("kind", message.kind, "POSTING_KIND_")
        reverses = optional("reverses_entry_id", message.reverses_entry_id, LONG_ID)
        require!((kind == :reversal) == !reverses.nil?, "a reversal must name the entry it cancels, and only a reversal")
        Posting.new(
          posting_id: text("posting_id", message.posting_id, LONG_ID), entry_id: text("entry_id", message.entry_id, LONG_ID),
          account_id: text("account_id", message.account_id, ACCOUNT), kind:,
          money: Money.new(micros: message.amount_micros, currency: text("currency", message.currency, CURRENCY)),
          award_id: text("award_id", message.award_id, ID), event_id: optional("event_id", message.event_id, ID),
          reverses_entry_id: reverses, event_time_us: time(message)
        )
      end

      def delivery(message)
        numbers = %i[from_us to_us owed_j evidence_j metered_j accepted_j].to_h { [it, message[it.to_s]] }
        require!(numbers.values.none?(&:negative?), "a time or an energy is negative")
        Delivery.new(
          message_id: message_id(message), event_id: text("event_id", message.event_id, ID),
          award_id: text("award_id", message.award_id, ID), device_id: text("device_id", message.device_id, ID),
          verdict: name("verdict", message.verdict, "DELIVERY_VERDICT_"), **numbers
        )
      end

      def manifest(message)
        require!(!message.armed_w.negative?, "a power is negative")
        Manifest.new(
          message_id: message_id(message), event_id: text("event_id", message.event_id, ID),
          award_id: text("award_id", message.award_id, ID), armed_w: message.armed_w
        )
      end

      def grid_event(message)
        phase = name("phase", message.phase, "GRID_EVENT_PHASE_")
        require!(phase == :opened || message.closed_at_us >= message.opened_at_us, "it closed before it opened")
        GridEvent.new(
          event_id: text("event_id", message.event_id, ID), opened_at_us: message.opened_at_us,
          closed_at_us: (message.closed_at_us if phase == :closed), nadir_uhz: message.nadir_uhz
        )
      end

      def award(message)
        require!(message.period_start_us < message.period_end_us, "the period is empty")
        numbers = [message.awarded_w, message.availability_price_micros_per_mw_h, message.utilisation_price_micros_per_mwh]
        require!(numbers.none?(&:negative?), "a power or a price is negative")
        Award.new(
          message_id: message_id(message), award_id: text("award_id", message.award_id, ID),
          period_start_us: message.period_start_us, period_end_us: message.period_end_us, awarded_w: message.awarded_w,
          availability_micros_per_mw_h: message.availability_price_micros_per_mw_h,
          utilisation_micros_per_mwh: message.utilisation_price_micros_per_mwh,
          currency: text("currency", message.currency, CURRENCY)
        )
      end

      def message_id(message) = text("message_id", message.meta&.message_id.to_s, LONG_ID)
      def time(message) = message.meta&.event_time_us || raise(Unusable, "it has no time")
      def optional(what, value, pattern) = value.empty? ? nil : text(what, value, pattern)

      def text(what, value, pattern)
        require!(pattern.match?(value), "#{what} is not one")
        value
      end

      # :POSTING_KIND_FEE => :fee. A value this service does not know yet arrives as a number.
      def name(what, value, prefix)
        require!(value.is_a?(Symbol) && !value.end_with?("_UNSPECIFIED"), "the #{what} is unknown")
        value.to_s.delete_prefix(prefix).downcase.to_sym
      end

      def require!(holds, otherwise)
        raise Unusable, otherwise unless holds
      end
    end
  end
end
