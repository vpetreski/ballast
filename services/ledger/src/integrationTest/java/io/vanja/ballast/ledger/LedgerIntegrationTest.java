package io.vanja.ballast.ledger;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.sun.net.httpserver.HttpServer;
import io.vanja.ballast.contracts.ledger.v1.PostingKind;
import io.vanja.ballast.ledger.domain.Award;
import io.vanja.ballast.ledger.domain.Delivery;
import io.vanja.ballast.ledger.domain.Fact;
import io.vanja.ballast.ledger.domain.Manifest;
import io.vanja.ballast.ledger.domain.Story;
import io.vanja.ballast.ledger.domain.Verdict;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.TimeUnit;
import java.util.stream.Collectors;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

class LedgerIntegrationTest {
  private static final int HOMES = 50;
  private static final String EVENT = "7427c33867015b6c";

  /** What market sells in the skeleton: four hours, one 4 kW share of the award per home. */
  private static final Award AWARD =
      new Award(
          "award-1", "award-1", 0, 14_400_000_000L, 4_000 * HOMES, 12_000_000, 180_000_000, "ISL");

  private final Stack stack = new Stack();

  @AfterEach
  void stop() throws Exception {
    stack.close();
  }

  /**
   * The numbers skeleton/e2e.py must expect: the trip of the reference model, paid by the real
   * service.
   */
  @Test
  void oneTripIsPaidToTheLastMillionth() throws Exception {
    long joules = joulesPerHome();
    Stack.App app = stack.start();
    // Two messages that can never be used come first, on the partitions the good ones use.
    stack.raw(Stack.AWARDS, "award-1", "not protobuf".getBytes(StandardCharsets.UTF_8));
    stack.raw(Stack.MANIFESTS, EVENT, new byte[0]);
    trip(joules).forEach(stack::send);
    // Each home has four postings: availability and its fee, utilisation and its fee.
    settled(app, 4 * HOMES + 4);

    JsonNode books = app.get("/v1/books");
    assertEquals(0, books.get("sum_micros").asLong());
    assertEquals(0, books.get("unbalanced_entries").asLong());
    assertEquals(2, books.get("rejected_messages").asLong());
    assertEquals(1, books.get("settled_events").asLong());

    // The same sums as in the README, by hand: whole amounts are rounded down, the first homes get
    // what is left over.
    long energy = HOMES * joules * 180_000_000 / 3_600_000_000L;
    long energyFee = energy / 10;
    JsonNode first = app.get("/v1/accounts/member:home-00001");
    Map<String, Long> lines = new HashMap<>();
    first
        .get("newest_entries")
        .forEach(line ->
            lines.put(
                line.get("kind").asString() + " " + line.get("event_id").asString(),
                line.get("amount_micros").asLong()));
    assertEquals(
        Map.of(
            "AVAILABILITY ",
            192_000L,
            "FEE ",
            -19_200L,
            "UTILISATION " + EVENT,
            Math.ceilDiv(energy, HOMES),
            "FEE " + EVENT,
            -Math.ceilDiv(energyFee, HOMES)),
        lines);
    System.out.println(joules + " J per home, home-00001: " + first);

    assertEquals(
        -(9_600_000 + energy),
        app.get("/v1/accounts/operator").get("balance_micros").get("ISL").asLong());
    assertEquals(
        960_000 + energyFee,
        app.get("/v1/accounts/platform").get("balance_micros").get("ISL").asLong());

    var published = stack.published();
    assertEquals(4 * HOMES + 4, published.size());
    for (var record : published) {
      var posting = Stack.posting(record);
      assertEquals(posting.getAccountId() + "/" + posting.getPostingId(), record.key());
      boolean forTheAward = posting.getEventId().isEmpty();
      assertTrue(forTheAward || posting.getEventId().equals(EVENT));
      assertTrue(posting.getKind() != PostingKind.POSTING_KIND_UNSPECIFIED);
    }
    assertEquals(stack.balances(stack.database), stack.publishedBalances());

    app.process().destroy(); // SIGTERM
    assertTrue(app.process().waitFor(10, TimeUnit.SECONDS), "stops within ten seconds");
    for (String line : app.logs().lines().toList()) {
      JsonNode json =
          new JsonMapper().readTree(line); // one JSON object per line, from the first to the last
      assertTrue(json.hasNonNull("ts") && json.hasNonNull("level") && json.hasNonNull("msg"), line);
      assertEquals("ledger", json.get("service").asString());
      assertFalse(json.get("level").asString().equals("ERROR"), line);
    }
  }

  @Test
  void aCorrectionIsAReversalAndANewEntry() throws Exception {
    Stack.App app = stack.start();
    List<Fact> facts = trip(100_000);
    facts.forEach(stack::send);
    settled(app, 4 * HOMES + 4);

    // Dispatch finds out that one home delivered half. The new delivery alone changes nothing.
    List<Delivery> deliveries = deliveries(facts);
    Delivery corrected =
        new Delivery(
            "late", EVENT, "award-1", "home-00001", 50_000, 50_000, 50_000, Verdict.DELIVERED);
    deliveries.set(0, corrected);
    stack.send(corrected);
    stack.until(app, "parked", () -> app.get("/v1/books").get("parked_events").size() == 1);
    assertEquals(4 * HOMES + 4, app.get("/v1/books").get("postings").asLong());

    stack.send(Story.manifest("late", EVENT, "award-1", deliveries, 4_000 * HOMES));
    // Utilisation and its fee change: each is reversed and booked again. Availability stays.
    settled(app, 4 * HOMES + 4 + 4 * (HOMES + 1));
    assertEquals(
        2, stack.number(stack.database, "select count(*) from entries where kind = 'REVERSAL'"));
    assertEquals(
        1,
        stack.number(
            stack.database,
            "select count(distinct reverses_entry_id) from entries where reverses_entry_id like '%.utilisation.%'"));
    assertEquals(
        2_500 - 250 + 192_000 - 19_200, stack.balances(stack.database).get("member:home-00001"));
    assertEquals(0, app.get("/v1/books").get("unbalanced_entries").asLong());
    assertEquals(stack.balances(stack.database), stack.publishedBalances());
  }

  @Test
  void theDatabaseItselfRefusesToChangeOrUnbalanceTheBooks() throws Exception {
    Stack.App app = stack.start();
    trip(100_000).forEach(stack::send);
    settled(app, 4 * HOMES + 4);
    for (String forbidden :
        List.of(
            "update postings set amount_micros = 1 where account_id = 'operator'",
            "delete from postings",
            "truncate postings",
            "update entries set kind = 'FEE'",
            "delete from entries",
            "insert into postings select posting_id || 'x', entry_id, account_id, 5 from postings limit 1",
            "insert into postings select posting_id || 'x', entry_id, account_id, amount_micros from postings")) {
      SQLException e = assertThrows(SQLException.class, () -> stack.sql(forbidden), forbidden);
      assertTrue(Set.of("23001", "23514").contains(e.getSQLState()), forbidden + ": " + e);
    }
    assertEquals(4 * HOMES + 4, app.get("/v1/books").get("postings").asLong());
  }

  @Test
  void killedWhileBookingItStartsAgainAsIfNothingHadHappened() throws Exception {
    Stack.App app = stack.start();
    try (Connection gate = pauseAt("after insert on outbox")) {
      trip(100_000).forEach(stack::send);
      stack.until(app, "booking", this::paused);
      app.kill();
      assertEquals(0, stack.number(stack.database, "select count(*) from postings"));
      open(gate);
    }
    Stack.App next = stack.start();
    settled(next, 4 * HOMES + 4);
    assertEquals(4 * HOMES + 4, stack.published().size());
    assertEquals(stack.balances(stack.database), stack.publishedBalances());
  }

  @Test
  void killedAfterSendingItSendsTheSamePostingsAgain() throws Exception {
    Stack.App app = stack.start();
    try (Connection gate = pauseAt("before delete on outbox")) {
      trip(100_000).forEach(stack::send);
      stack.until(app, "sending", this::paused);
      app.kill();
      assertEquals(4 * HOMES + 4, stack.published().size());
      open(gate);
    }
    Stack.App next = stack.start();
    settled(next, 4 * HOMES + 4);
    var published = stack.published();
    assertEquals(2 * (4 * HOMES + 4), published.size());
    Map<String, List<byte[]>> byKey =
        published.stream()
            .collect(
                Collectors.groupingBy(
                    r -> r.key(), Collectors.mapping(r -> r.value(), Collectors.toList())));
    assertEquals(4 * HOMES + 4, byKey.size());
    byKey.forEach((key, twice) -> assertTrue(Arrays.equals(twice.get(0), twice.get(1)), key));
    assertEquals(stack.balances(stack.database), stack.publishedBalances());
  }

  /**
   * A frozen process keeps its connections and with them the writer's lock, unlike a killed one.
   */
  @Test
  void aLedgerThatFreezesInATransactionDoesNotStopItsTwin() throws Exception {
    Stack.App frozen = stack.start();
    try (Connection gate = pauseAt("after insert on outbox")) {
      trip(100_000).forEach(stack::send);
      stack.until(frozen, "booking", this::paused);
      frozen.signal("STOP");
      open(gate);
    }
    Stack.App twin = stack.start();
    settled(twin, 4 * HOMES + 4);
    frozen.signal("CONT");
    stack.until(frozen, "awake", () -> frozen.logs().contains("failed and will be tried again"));
    settled(twin, 4 * HOMES + 4);
    assertEquals(stack.balances(stack.database), stack.publishedBalances());
  }

  /**
   * Random stories with corrections through two ledgers at once, killed again and again. Then a
   * start with the same database, one with an empty database, and one whose topics are shorter than
   * they were.
   */
  @Test
  void anyOrderTwoLedgersKillsAndARebuildEndInTheSameBooks() throws Exception {
    List<List<Fact>> arrivals = new ArrayList<>();
    List<Fact> facts = new ArrayList<>();
    for (int i = 0; i < 40; i++) {
      Random random = new Random(i);
      List<Fact> story = Story.tell("s" + i, random, 1 + random.nextInt(3), true);
      facts.addAll(story);
      arrivals.addAll(Story.arrive(random, story));
    }
    long events =
        facts.stream()
            .filter(Manifest.class::isInstance)
            .map(f -> ((Manifest) f).eventId())
            .distinct()
            .count();
    Map<String, Long> expected = Story.expected(facts);

    Stack.App first = stack.launch(stack.database, Map.of());
    Stack.App second = stack.start();
    Random random = new Random(1);
    for (int i = 0; i < arrivals.size(); i++) {
      arrivals.get(i).forEach(stack::send);
      Thread.sleep(1);
      if (i % (arrivals.size() / 2) == arrivals.size() / 4) {
        Thread.sleep(random.nextInt(300));
        first.kill();
        first = second;
        second = stack.start();
      }
    }
    Stack.App app = second;
    stack.until(
        app,
        "every event settled",
        () -> quiet(app, events) && expected.equals(stack.balances(stack.database)));
    assertEquals(expected, stack.publishedBalances());

    first.kill();
    second.kill();
    long postings = stack.number(stack.database, "select count(*) from postings");
    int published = stack.published().size();
    Stack.App again = stack.start();
    stack.send(new Award("last", "last", 0, 1, 1, 1, 1, "ISL"));
    stack.until(again, "the last word read", () -> stack.allRead(stack.database));
    assertEquals(postings, stack.number(stack.database, "select count(*) from postings"));
    assertEquals(published, stack.published().size());
    again.kill();

    // Kafka remembers how far the group had read. It must not matter.
    String rebuilt = stack.createDatabase();
    Stack.App rebuild = stack.launch(rebuilt, Map.of());
    stack.until(
        rebuild,
        "rebuilt",
        () -> quiet(rebuild, events) && expected.equals(stack.balances(rebuilt)));
    assertEquals(expected, stack.publishedBalances());

    rebuild.kill();
    try (Connection db = stack.connect(rebuilt);
        var statement = db.createStatement()) {
      statement.execute("update places set next_offset = next_offset + 1000000");
    }
    Stack.App replaced = stack.launch(rebuilt, Map.of());
    stack.until(
        replaced,
        "read from the beginning",
        () -> stack.allRead(rebuilt) && expected.equals(stack.balances(rebuilt)));
  }

  @Test
  void telemetryGoesToTheCollectorAndLinksSettlementToItsCauses() throws Exception {
    Set<String> paths = ConcurrentHashMap.newKeySet();
    List<String> spans = new java.util.concurrent.CopyOnWriteArrayList<>();
    HttpServer collector =
        HttpServer.create(new InetSocketAddress(InetAddress.getLoopbackAddress(), 0), 0);
    collector.createContext(
        "/",
        exchange -> {
          byte[] body = exchange.getRequestBody().readAllBytes();
          paths.add(exchange.getRequestURI().getPath());
          spans.add(new String(body, StandardCharsets.ISO_8859_1));
          exchange.sendResponseHeaders(200, -1);
          exchange.close();
        });
    collector.start();
    try {
      Stack.App app =
          stack.launch(
              stack.database,
              Map.of(
                  "OTEL_EXPORTER_OTLP_ENDPOINT",
                  "http://127.0.0.1:" + collector.getAddress().getPort(),
                  "MANAGEMENT_OTLP_METRICS_EXPORT_STEP",
                  "1s"));
      String cause = "0af7651916cd43dd8448eb211c80319c";
      trip(100_000).forEach(f -> stack.send(f, "00-" + cause + "-b7ad6b7169203331-01"));
      settled(app, 4 * HOMES + 4);
      stack.until(
          app,
          "all three signals",
          () -> paths.containsAll(Set.of("/v1/traces", "/v1/metrics", "/v1/logs")));
      byte[] id = java.util.HexFormat.of().parseHex(cause);
      stack.until(
          app,
          "a span linked to its cause",
          () ->
              spans.stream()
                  .anyMatch(s -> s.contains(new String(id, StandardCharsets.ISO_8859_1))));
      assertTrue(
          stack.published().stream().allMatch(r -> r.headers().lastHeader("traceparent") != null));
    } finally {
      collector.stop(0);
    }
  }

  private void settled(Stack.App app, long postings) throws Exception {
    stack.until(
        app,
        postings + " postings booked and published",
        () -> {
          JsonNode books = app.get("/v1/books");
          return books.get("postings").asLong() == postings
              && books.get("unpublished_postings").asLong() == 0
              && books.get("parked_events").isEmpty();
        });
  }

  private boolean quiet(Stack.App app, long events) throws Exception {
    JsonNode books = app.get("/v1/books");
    return books.get("settled_events").asLong() == events
        && books.get("unpublished_postings").asLong() == 0;
  }

  /** Every home delivers the same energy, as in the skeleton. */
  private static List<Fact> trip(long joules) {
    List<Fact> facts = new ArrayList<>();
    for (int home = 1; home <= HOMES; home++) {
      String device = "home-%05d".formatted(home);
      facts.add(
          new Delivery(
              "verified-" + device,
              EVENT,
              "award-1",
              device,
              joules,
              joules,
              joules,
              Verdict.DELIVERED));
    }
    facts.add(
        Story.manifest("manifest-" + EVENT, EVENT, "award-1", deliveries(facts), 4_000 * HOMES));
    facts.add(AWARD); // last, although it was first: a delivery waits for its award
    return facts;
  }

  private static List<Delivery> deliveries(List<Fact> facts) {
    List<Delivery> deliveries = new ArrayList<>();
    for (Fact fact : facts) {
      if (fact instanceof Delivery d) {
        deliveries.add(d);
      }
    }
    return deliveries;
  }

  /**
   * The droop curve of the scenario over the frequency of the reference model, a tenth of a second
   * at a time.
   */
  private static long joulesPerHome() throws Exception {
    JsonNode trace =
        new JsonMapper()
            .readTree(
                Files.readString(
                    Path.of(System.getProperty("ballast.root"), "conformance/vectors/trip.json")))
            .get("B")
            .get("trace");
    long joules = 0;
    for (JsonNode sample : trace) {
      long frequencyUhz = sample.get(1).decimalValue().movePointRight(6).longValueExact();
      long below = Math.clamp(50_000_000 - 15_000 - frequencyUhz, 0, 500_000 - 15_000);
      joules += 4_000 * below / (500_000 - 15_000) / 10;
    }
    return joules;
  }

  /**
   * Makes the ledger stop inside its transaction at a chosen statement, until the returned
   * connection lets it go on.
   */
  private Connection pauseAt(String moment) throws SQLException {
    stack.sql(
        "create function pause() returns trigger language plpgsql as 'begin perform pg_advisory_xact_lock(99); return null; end'");
    stack.sql("create trigger pause " + moment + " for each statement execute function pause()");
    Connection gate = stack.connect(stack.database);
    try (var s = gate.createStatement()) {
      s.execute("select pg_advisory_lock(99)");
    }
    return gate;
  }

  private boolean paused() throws SQLException {
    return stack.number(
            stack.database,
            "select count(*) from pg_locks where locktype = 'advisory' and objid = 99 and not granted")
        > 0;
  }

  private static void open(Connection gate) throws SQLException {
    try (var s = gate.createStatement()) {
      s.execute("select pg_advisory_unlock(99)");
    }
  }
}
