package io.vanja.ballast.ledger.adapter;

import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import io.vanja.ballast.ledger.domain.Award;
import io.vanja.ballast.ledger.domain.Delivery;
import io.vanja.ballast.ledger.domain.Draft;
import io.vanja.ballast.ledger.domain.Entry;
import io.vanja.ballast.ledger.domain.Fact;
import io.vanja.ballast.ledger.domain.Kind;
import io.vanja.ballast.ledger.domain.LedgerStore;
import io.vanja.ballast.ledger.domain.Manifest;
import io.vanja.ballast.ledger.domain.Outcome;
import io.vanja.ballast.ledger.domain.Posting;
import io.vanja.ballast.ledger.domain.Scope;
import io.vanja.ballast.ledger.domain.Standing;
import io.vanja.ballast.ledger.domain.Verdict;
import java.util.ArrayList;
import java.util.Collection;
import java.util.List;
import java.util.Optional;
import java.util.Set;
import java.util.SortedMap;
import java.util.TreeMap;
import java.util.TreeSet;
import java.util.function.Function;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.stereotype.Repository;

/** Plain SQL. Rows travel as arrays, so a settlement of any size is a handful of statements. */
@Repository
class PostgresStore implements LedgerStore {
  private static final long WRITER_LOCK = 7480;

  private final JdbcClient jdbc;
  private final Outbox outbox;
  private final Counter rejected;

  PostgresStore(JdbcClient jdbc, Outbox outbox, MeterRegistry metrics) {
    this.jdbc = jdbc;
    this.outbox = outbox;
    this.rejected = metrics.counter("ledger.messages.rejected");
  }

  /**
   * One writer at a time until this transaction ends. Without it, two ledgers that receive the
   * manifest and the last delivery at the same moment would each wait for the other's message for
   * ever.
   */
  void lock() {
    jdbc.sql("select pg_advisory_xact_lock(?)").param(WRITER_LOCK).query().listOfRows();
  }

  void reject(ConsumerRecord<String, byte[]> record, String reason) {
    int added =
        jdbc.sql("insert into rejected values (?, ?, ?, ?, ?) on conflict do nothing")
            .params(record.topic(), record.partition(), record.offset(), reason, record.value())
            .update();
    rejected.increment(added);
  }

  @Override
  public Set<String> keep(List<Fact> facts) {
    List<Award> awards = new ArrayList<>();
    List<Delivery> deliveries = new ArrayList<>();
    List<Manifest> manifests = new ArrayList<>();
    for (Fact fact : facts) {
      switch (fact) {
        case Award award -> awards.add(award);
        case Delivery delivery -> deliveries.add(delivery);
        case Manifest manifest -> manifests.add(manifest);
      }
    }
    Set<String> events = new TreeSet<>();
    if (!awards.isEmpty()) {
      events.addAll(keepAwards(awards));
    }
    if (!deliveries.isEmpty()) {
      events.addAll(keepDeliveries(deliveries));
    }
    if (!manifests.isEmpty()) {
      events.addAll(keepManifests(manifests));
    }
    return events;
  }

  private List<String> keepAwards(List<Award> awards) {
    List<String> added =
        jdbc.sql(
                """
                insert into awards (message_id, award_id, period_start_us, period_end_us, awarded_w,
                    availability_micros_per_mw_h, utilisation_micros_per_mwh, currency)
                select a, b, c, d, e, f, g, h
                  from unnest(?::text[], ?::text[], ?::bigint[], ?::bigint[], ?::bigint[], ?::bigint[], ?::bigint[], ?::text[])
                       with ordinality as t (a, b, c, d, e, f, g, h, n)
                 order by n
                on conflict do nothing returning award_id
                """)
            .params(
                texts(awards, Award::messageId),
                texts(awards, Award::awardId),
                longs(awards, Award::periodStartUs),
                longs(awards, Award::periodEndUs),
                longs(awards, Award::awardedW),
                longs(awards, Award::availabilityMicrosPerMwH),
                longs(awards, Award::utilisationMicrosPerMwh),
                texts(awards, Award::currency))
            .query(String.class)
            .list();
    return jdbc.sql("select distinct event_id from manifests where award_id = any(?::text[])")
        .params((Object) texts(added, Function.identity()))
        .query(String.class)
        .list();
  }

  private List<String> keepDeliveries(List<Delivery> deliveries) {
    return jdbc.sql(
            """
            insert into deliveries (message_id, event_id, award_id, device_id, owed_j, metered_j, accepted_j, verdict)
            select a, b, c, d, e, f, g, h
              from unnest(?::text[], ?::text[], ?::text[], ?::text[], ?::bigint[], ?::bigint[], ?::bigint[], ?::text[])
                   with ordinality as t (a, b, c, d, e, f, g, h, n)
             order by n
            on conflict do nothing returning event_id
            """)
        .params(
            texts(deliveries, Delivery::messageId),
            texts(deliveries, Delivery::eventId),
            texts(deliveries, Delivery::awardId),
            texts(deliveries, Delivery::deviceId),
            longs(deliveries, Delivery::owedJ),
            longs(deliveries, Delivery::meteredJ),
            longs(deliveries, Delivery::acceptedJ),
            texts(deliveries, d -> d.verdict().name()))
        .query(String.class)
        .list();
  }

  private List<String> keepManifests(List<Manifest> manifests) {
    return jdbc.sql(
            """
            insert into manifests (message_id, event_id, award_id, event_time_us, deliveries, accepted_j, sha256, armed_w)
            select a, b, c, d, e, f, g, h
              from unnest(?::text[], ?::text[], ?::text[], ?::bigint[], ?::bigint[], ?::bigint[], ?::text[], ?::bigint[])
                   with ordinality as t (a, b, c, d, e, f, g, h, n)
             order by n
            on conflict do nothing returning event_id
            """)
        .params(
            texts(manifests, Manifest::messageId),
            texts(manifests, Manifest::eventId),
            texts(manifests, Manifest::awardId),
            longs(manifests, Manifest::eventTimeUs),
            longs(manifests, m -> (long) m.deliveries()),
            longs(manifests, Manifest::acceptedJ),
            texts(manifests, Manifest::sha256),
            longs(manifests, Manifest::armedW))
        .query(String.class)
        .list();
  }

  @Override
  public Optional<Award> award(String awardId) {
    return jdbc.sql("select * from awards where award_id = ? order by seq desc limit 1")
        .param(awardId)
        .query((row, _) ->
            new Award(
                row.getString("message_id"),
                row.getString("award_id"),
                row.getLong("period_start_us"),
                row.getLong("period_end_us"),
                row.getLong("awarded_w"),
                row.getLong("availability_micros_per_mw_h"),
                row.getLong("utilisation_micros_per_mwh"),
                row.getString("currency")))
        .optional();
  }

  @Override
  public Optional<Manifest> manifest(String eventId) {
    return jdbc.sql("select * from manifests where event_id = ? order by seq desc limit 1")
        .param(eventId)
        .query((row, _) ->
            new Manifest(
                row.getString("message_id"),
                row.getString("event_id"),
                row.getString("award_id"),
                row.getLong("event_time_us"),
                row.getInt("deliveries"),
                row.getLong("accepted_j"),
                row.getString("sha256"),
                row.getLong("armed_w")))
        .optional();
  }

  @Override
  public List<Delivery> deliveries(String eventId) {
    return jdbc.sql(
            "select distinct on (device_id) * from deliveries where event_id = ? order by device_id, seq desc")
        .param(eventId)
        .query((row, _) ->
            new Delivery(
                row.getString("message_id"),
                row.getString("event_id"),
                row.getString("award_id"),
                row.getString("device_id"),
                row.getLong("owed_j"),
                row.getLong("metered_j"),
                row.getLong("accepted_j"),
                Verdict.valueOf(row.getString("verdict"))))
        .list();
  }

  @Override
  public void outcome(String eventId, Outcome outcome) {
    String state;
    String reason;
    switch (outcome) {
      case Outcome.Waiting(String why) -> {
        state = "WAITING";
        reason = why;
      }
      case Outcome.Parked(String why) -> {
        state = "PARKED";
        reason = why;
      }
      case Outcome.Settled() -> {
        state = "SETTLED";
        reason = null;
      }
    }
    jdbc.sql(
            """
            insert into outcomes values (?, ?, ?)
            on conflict (event_id) do update set state = excluded.state, reason = excluded.reason
            """)
        .params(eventId, state, reason)
        .update();
  }

  @Override
  public Optional<String> enrol(
      String eventId, String awardId, long armedW, SortedMap<String, Standing> homes) {
    Optional<String> before =
        jdbc.sql("select award_id from settlements where event_id = ?")
            .param(eventId)
            .query(String.class)
            .optional();
    jdbc.sql(
            """
            insert into settlements values (?, ?, ?)
            on conflict (event_id) do update set award_id = excluded.award_id, armed_w = excluded.armed_w
            """)
        .params(eventId, awardId, armedW)
        .update();
    jdbc.sql("delete from homes where event_id = ?").param(eventId).update();
    jdbc.sql(
            """
            insert into homes (event_id, device_id, standing)
            select ?, device_id, standing from unnest(?::text[], ?::text[]) as t (device_id, standing)
            """)
        .params(
            eventId, homes.keySet().toArray(String[]::new), texts(homes.values(), Standing::name))
        .update();
    return before;
  }

  @Override
  public long armedW(String awardId) {
    return jdbc.sql("select coalesce(min(armed_w), 0) from settlements where award_id = ?")
        .param(awardId)
        .query(Long.class)
        .single();
  }

  @Override
  public SortedMap<String, Standing> homes(String awardId) {
    SortedMap<String, Standing> homes = new TreeMap<>();
    jdbc.sql(
            "select distinct device_id, standing from homes join settlements using (event_id) where award_id = ?")
        .param(awardId)
        .query(row -> {
          homes.merge(
              row.getString("device_id"),
              Standing.valueOf(row.getString("standing")),
              (a, b) -> a.compareTo(b) >= 0 ? a : b);
        });
    return homes;
  }

  @Override
  public List<Entry.Header> history(Scope scope) {
    return jdbc.sql(
            """
            select entry_id, kind, digest,
                   exists (select from entries r where r.reverses_entry_id = e.entry_id) as reversed
              from entries e where scope = ? and scope_id = ? and kind <> 'REVERSAL' order by seq
            """)
        .params(name(scope), scope.id())
        .query((row, _) ->
            new Entry.Header(
                row.getString("entry_id"),
                Kind.valueOf(row.getString("kind")),
                row.getString("digest"),
                row.getBoolean("reversed")))
        .list();
  }

  @Override
  public Entry entry(String entryId) {
    List<Posting> postings =
        jdbc.sql("select account_id, amount_micros from postings where entry_id = ?")
            .param(entryId)
            .query((row, _) -> new Posting(row.getString(1), row.getLong(2)))
            .list();
    return jdbc.sql("select * from entries where entry_id = ?")
        .param(entryId)
        .query((row, _) ->
            new Entry(
                entryId,
                new Draft(
                    row.getString("scope").equals("AWARD")
                        ? new Scope.OfAward(row.getString("scope_id"))
                        : new Scope.OfEvent(row.getString("scope_id")),
                    Kind.valueOf(row.getString("kind")),
                    row.getString("award_id"),
                    row.getLong("event_time_us"),
                    row.getString("currency"),
                    postings),
                Optional.ofNullable(row.getString("reverses_entry_id"))))
        .single();
  }

  @Override
  public void append(List<Entry> entries) {
    for (Entry entry : entries) {
      Draft content = entry.content();
      jdbc.sql(
              """
              insert into entries (entry_id, scope, scope_id, kind, digest, award_id, event_time_us, currency, reverses_entry_id)
              values (?, ?, ?, ?, ?, ?, ?, ?, ?)
              """)
          .params(
              entry.entryId(),
              name(content.scope()),
              content.scope().id(),
              content.kind().name(),
              content.digest(),
              content.awardId(),
              content.eventTimeUs(),
              content.currency(),
              entry.reverses().orElse(null))
          .update();
      jdbc.sql(
              """
              insert into postings (posting_id, entry_id, account_id, amount_micros)
              select posting_id, ?, account_id, amount from unnest(?::text[], ?::text[], ?::bigint[]) as t (posting_id, account_id, amount)
              """)
          .params(
              entry.entryId(),
              texts(content.postings(), entry::postingId),
              texts(content.postings(), Posting::accountId),
              longs(content.postings(), Posting::amountMicros))
          .update();
    }
    outbox.queue(entries);
  }

  private static String name(Scope scope) {
    return switch (scope) {
      case Scope.OfAward _ -> "AWARD";
      case Scope.OfEvent _ -> "EVENT";
    };
  }

  private static <T> String[] texts(Collection<T> rows, Function<T, String> column) {
    return rows.stream().map(column).toArray(String[]::new);
  }

  private static <T> Long[] longs(List<T> rows, Function<T, Long> column) {
    return rows.stream().map(column).toArray(Long[]::new);
  }
}
