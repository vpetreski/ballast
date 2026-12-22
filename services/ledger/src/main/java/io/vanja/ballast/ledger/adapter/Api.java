package io.vanja.ballast.ledger.adapter;

import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import org.springframework.http.ResponseEntity;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.kafka.config.KafkaListenerEndpointRegistry;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RestController;

/** Read only. The books change through facts, never through this door. */
@RestController
class Api {
  private static final int NEWEST = 200;

  record Books(
      long postings,
      long sumMicros,
      long unbalancedEntries,
      long settledEvents,
      long waitingEvents,
      List<ParkedEvent> parkedEvents,
      long rejectedMessages,
      long unpublishedPostings) {}

  record ParkedEvent(String eventId, String reason) {}

  /** Money of different currencies is never added up. */
  record AccountView(String accountId, Map<String, Long> balanceMicros, List<Line> newestEntries) {}

  record Line(
      String entryId,
      String kind,
      String awardId,
      String eventId,
      long amountMicros,
      String currency,
      String reversesEntryId) {}

  private final JdbcClient jdbc;
  private final KafkaListenerEndpointRegistry listeners;

  Api(JdbcClient jdbc, KafkaListenerEndpointRegistry listeners) {
    this.jdbc = jdbc;
    this.listeners = listeners;
  }

  /** Healthy once it can do its job: it reads the topics and the database answers. */
  @GetMapping("/healthz")
  ResponseEntity<Map<String, String>> health() {
    var listener = listeners.getListenerContainer(Inbox.LISTENER);
    var partitions = listener == null ? null : listener.getAssignedPartitions();
    boolean ok =
        partitions != null
            && !partitions.isEmpty()
            && jdbc.sql("select 1").query(Integer.class).single() == 1;
    return ResponseEntity.status(ok ? 200 : 503)
        .body(Map.of("status", ok ? "ok" : "starting", "service", "ledger"));
  }

  /** Adds up every posting on every call: the answer is a proof, not a cached claim. */
  @GetMapping("/v1/books")
  Books books() {
    List<ParkedEvent> parked =
        jdbc.sql("select event_id, reason from outcomes where state = 'PARKED' order by event_id")
            .query((row, _) -> new ParkedEvent(row.getString(1), row.getString(2)))
            .list();
    return jdbc.sql(
            """
            select coalesce(sum(sides), 0)::bigint as postings,
                   coalesce(sum(total), 0)::bigint as sum_micros,
                   count(*) filter (where total <> 0) as unbalanced,
                   (select count(*) from outcomes where state = 'SETTLED') as settled,
                   (select count(*) from outcomes where state = 'WAITING') as waiting,
                   (select count(*) from rejected) as rejected,
                   (select count(*) from outbox) as unpublished
              from (select count(*) as sides, sum(amount_micros) as total from postings group by entry_id) entries
            """)
        .query((row, _) ->
            new Books(
                row.getLong("postings"),
                row.getLong("sum_micros"),
                row.getLong("unbalanced"),
                row.getLong("settled"),
                row.getLong("waiting"),
                parked,
                row.getLong("rejected"),
                row.getLong("unpublished")))
        .single();
  }

  @GetMapping("/v1/accounts/{id}")
  ResponseEntity<AccountView> account(@PathVariable String id) {
    Map<String, Long> balances = new TreeMap<>();
    jdbc.sql(
            """
            select currency, sum(amount_micros)::bigint from postings join entries using (entry_id)
             where account_id = ? group by currency
            """)
        .param(id)
        .query(row -> {
          balances.put(row.getString(1), row.getLong(2));
        });
    if (balances.isEmpty()) {
      return ResponseEntity.notFound().build();
    }
    List<Line> lines =
        jdbc.sql(
                """
                select e.*, p.amount_micros from postings p join entries e using (entry_id)
                 where p.account_id = ? order by e.seq desc limit ?
                """)
            .params(id, NEWEST)
            .query((row, _) ->
                new Line(
                    row.getString("entry_id"),
                    row.getString("kind"),
                    row.getString("award_id"),
                    row.getString("scope").equals("EVENT") ? row.getString("scope_id") : "",
                    row.getLong("amount_micros"),
                    row.getString("currency"),
                    row.getString("reverses_entry_id")))
            .list();
    return ResponseEntity.ok(new AccountView(id, balances, lines));
  }
}
