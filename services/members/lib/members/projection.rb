# frozen_string_literal: true

require_relative "decoder"

module Members
  # Writes records. Each statement may run any number of times with the same record and changes nothing after the first.
  class Projection
    # Held by the connection that writes. If the connection is lost, so is the lock, and nothing half-written remains.
    WRITER_LOCK = 7491

    # The ledger never gives one posting_id to two different contents. Should it happen, the first stays, no row comes back,
    # and the second is rejected: a statement is corrected by a reversal or not at all. Only the time may move, because a
    # ledger that was rebuilt can publish an old posting again with the time of another message.
    POSTING = <<~SQL
      insert into postings as p (posting_id, entry_id, account_id, kind, amount_micros, currency, award_id, event_id,
                                 reverses_entry_id, event_time_us)
      values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
      on conflict (posting_id) do update set event_time_us = excluded.event_time_us
        where (p.entry_id, p.account_id, p.kind, p.amount_micros, p.currency, p.award_id, p.event_id, p.reverses_entry_id)
              is not distinct from
              (excluded.entry_id, excluded.account_id, excluded.kind, excluded.amount_micros, excluded.currency,
               excluded.award_id, excluded.event_id, excluded.reverses_entry_id)
    SQL
    AWARD = <<~SQL
      insert into awards (message_id, award_id, period_start_us, period_end_us, awarded_w, availability_micros_per_mw_h,
                          utilisation_micros_per_mwh, currency)
      values ($1, $2, $3, $4, $5, $6, $7, $8) on conflict do nothing
    SQL
    DELIVERY = <<~SQL
      insert into deliveries (message_id, event_id, award_id, device_id, from_us, to_us, owed_j, evidence_j, metered_j,
                              accepted_j, verdict)
      values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11) on conflict do nothing
    SQL
    MANIFEST = <<~SQL
      insert into manifests (message_id, event_id, award_id, armed_w) values ($1, $2, $3, $4) on conflict do nothing
    SQL
    # A closed event stays closed when its opening arrives again.
    GRID_EVENT = <<~SQL
      insert into grid_events as e (event_id, opened_at_us, closed_at_us, nadir_uhz) values ($1, $2, $3, $4)
      on conflict (event_id) do update
        set opened_at_us = excluded.opened_at_us, closed_at_us = excluded.closed_at_us, nadir_uhz = excluded.nadir_uhz
        where e.closed_at_us is null or excluded.closed_at_us is not null
    SQL
    REJECT = "insert into rejected values ($1, $2, $3, $4, $5) on conflict do nothing"
    ADVANCE = <<~SQL
      insert into offsets values ($1, $2, $3)
      on conflict (topic, kafka_partition) do update set next_offset = excluded.next_offset
    SQL
    STATEMENTS = { posting: POSTING, award: AWARD, delivery: DELIVERY, manifest: MANIFEST, grid_event: GRID_EVENT,
                   reject: REJECT, advance: ADVANCE }.freeze

    def initialize(connection)
      @connection = connection
      STATEMENTS.each { |name, sql| connection.prepare(name.to_s, sql) }
    end

    # One writer at a time. A second process gets false and may ask again.
    def claim = @connection.exec_params("select pg_try_advisory_lock($1)", [WRITER_LOCK]).getvalue(0, 0)

    def transaction(&) = @connection.transaction(&)

    # { ["grid.events.v1", 0] => 17 }
    def offsets
      @connection.exec("select * from offsets").each_row.to_h { |topic, partition, offset| [[topic, partition], offset] }
    end

    def keep(record)
      case record
      in Posting
        fields = record.to_h.except(:money)
        columns = fields.values_at(:posting_id, :entry_id, :account_id, :kind) + record.money.to_h.values +
                  fields.values_at(:award_id, :event_id, :reverses_entry_id, :event_time_us)
        raise Unusable, "this posting_id already says something else" if run(:posting, columns).zero?
      in Award then run(:award, record.to_h.values)
      in Delivery then run(:delivery, record.to_h.values)
      in Manifest then run(:manifest, record.to_h.values)
      in GridEvent then run(:grid_event, record.to_h.values)
      end
    end

    def reject(message, reason)
      payload = message.payload && { value: message.payload, format: 1 }
      run(:reject, [message.topic, message.partition, message.offset, reason, payload])
    end

    def advance(topic, partition, next_offset) = run(:advance, [topic, partition, next_offset])

    private

    def run(name, values) = @connection.exec_prepared(name.to_s, values).cmd_tuples
  end
end
