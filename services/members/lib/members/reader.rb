# frozen_string_literal: true

require "connection_pool"

require_relative "database"
require_relative "statement"

module Members
  # Reads what a statement is made of, all of it as of one moment.
  class Reader
    # An entry that adds up to zero is here in full, and then its homes can be counted.
    SHARES = <<~SQL
      select entry_id, count(*) filter (where account_id not in ('operator', 'platform')) from postings
       where entry_id in (select entry_id from postings where account_id = any($1) and kind = 'availability')
       group by entry_id having sum(amount_micros) = 0
    SQL

    def initialize(size)
      @pool = ConnectionPool.new(size:, timeout: 5) { Database.connect }
    end

    def statement(device_id)
      snapshot do |connection|
        accounts = list(["member:#{device_id}", "held:#{device_id}"])
        postings = rows(connection, "select * from postings where account_id = any($1)", accounts) { posting(it) }
        deliveries = rows(connection, "select * from deliveries where device_id = $1 order by seq", device_id) { delivery(it) }
        award_ids = (postings + deliveries).map(&:award_id)
        awards = awards(connection, award_ids)
        manifests = manifests(connection, award_ids)
        grid_events = grid_events(connection, (postings + deliveries).filter_map(&:event_id))
        shares = connection.exec_params(SHARES, [accounts]).values.to_h
        Statement.new(device_id:, postings:, deliveries:, awards:, manifests:, grid_events:, shares:)
      end
    end

    # Also the proof that the database answers.
    def rejected = snapshot { it.exec("select count(*) from rejected").getvalue(0, 0) }

    private

    # A connection can be dead since its last use, when the database was restarted. So a failure gets one more try, on a new one.
    def snapshot(again: true, &)
      @pool.with do |connection|
        connection.transaction do
          connection.exec("set transaction isolation level repeatable read, read only")
          yield connection
        end
      end
    rescue PG::Error
      raise unless again

      @pool.reload(&:close)
      snapshot(again: false, &)
    end

    def rows(connection, sql, value) = connection.exec_params(sql, [value]).map { yield it.transform_keys(&:to_sym) }

    def awards(connection, ids)
      rows(connection, "select * from awards where award_id = any($1) order by seq", list(ids)) { Award.new(**it.except(:seq)) }
    end

    def manifests(connection, ids)
      rows(connection, "select message_id, event_id, award_id, armed_w from manifests where award_id = any($1) order by seq",
           list(ids)) { Manifest.new(**it) }
    end

    def grid_events(connection, ids)
      rows(connection, "select * from grid_events where event_id = any($1)", list(ids)) { GridEvent.new(**it) }
    end

    def posting(row)
      money = Money.new(micros: row.delete(:amount_micros), currency: row.delete(:currency))
      Posting.new(**row, kind: row[:kind].to_sym, money:)
    end

    def delivery(row) = Delivery.new(**row.except(:seq), verdict: row[:verdict].to_sym)
    def list(values) = PG::TextEncoder::Array.new.encode(values.uniq)
  end
end
