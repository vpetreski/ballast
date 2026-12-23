package io.vanja.ballast.ledger;

import static org.junit.jupiter.api.Assertions.fail;

import com.google.protobuf.Message;
import io.vanja.ballast.contracts.common.v1.Meta;
import io.vanja.ballast.contracts.dispatch.v1.DeliveryManifest;
import io.vanja.ballast.contracts.dispatch.v1.DeliveryVerdict;
import io.vanja.ballast.contracts.dispatch.v1.DeliveryVerified;
import io.vanja.ballast.contracts.ledger.v1.Posting;
import io.vanja.ballast.ledger.domain.Award;
import io.vanja.ballast.ledger.domain.Delivery;
import io.vanja.ballast.ledger.domain.Fact;
import io.vanja.ballast.ledger.domain.Manifest;
import java.io.File;
import java.io.IOException;
import java.io.UncheckedIOException;
import java.net.ServerSocket;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse.BodyHandlers;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.SQLException;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.Callable;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.stream.Collectors;
import org.apache.kafka.clients.admin.Admin;
import org.apache.kafka.clients.admin.NewTopic;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.apache.kafka.clients.consumer.KafkaConsumer;
import org.apache.kafka.clients.producer.KafkaProducer;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.apache.kafka.common.TopicPartition;
import org.apache.kafka.common.serialization.ByteArrayDeserializer;
import org.apache.kafka.common.serialization.ByteArraySerializer;
import org.apache.kafka.common.serialization.StringDeserializer;
import org.apache.kafka.common.serialization.StringSerializer;
import org.testcontainers.kafka.KafkaContainer;
import org.testcontainers.postgresql.PostgreSQLContainer;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** Real Kafka, real PostgreSQL, and the ledger as separate processes that a test can kill. */
final class Stack {
  static final String AWARDS = "market.awards.v1";
  static final String DELIVERIES = "delivery.verified.v1";
  static final String MANIFESTS = "delivery.manifest.v1";
  static final String POSTINGS = "ledger.postings.v1";
  private static final Duration PATIENCE = Duration.ofMinutes(5);

  private final KafkaContainer kafka = new KafkaContainer("apache/kafka-native:4.4.0");

  /**
   * One server for all tests, a database for each. Testcontainers removes it when the tests end.
   */
  private static final PostgreSQLContainer POSTGRES =
      new PostgreSQLContainer("postgres:18.7-trixie").withUsername("ledger");

  private static final AtomicInteger DATABASES = new AtomicInteger();

  final String database;
  private final List<App> apps = new ArrayList<>();
  private final KafkaProducer<String, byte[]> producer;
  private final List<Future<?>> sent = new ArrayList<>();

  Stack() {
    kafka.start();
    POSTGRES.start(); // does nothing the second time
    database = createDatabase();
    try (Admin admin = Admin.create(Map.of("bootstrap.servers", kafka.getBootstrapServers()))) {
      admin
          .createTopics(
              List.of(
                  new NewTopic(AWARDS, 6, (short) 1),
                  new NewTopic(DELIVERIES, 6, (short) 1),
                  new NewTopic(MANIFESTS, 1, (short) 1),
                  new NewTopic(POSTINGS, 6, (short) 1)))
          .all()
          .get(PATIENCE.toSeconds(), TimeUnit.SECONDS);
    } catch (Exception e) {
      throw new IllegalStateException("no topics", e);
    }
    producer =
        new KafkaProducer<>(
            Map.of("bootstrap.servers", kafka.getBootstrapServers()),
            new StringSerializer(),
            new ByteArraySerializer());
  }

  /** One ledger process. */
  record App(Process process, int port, Path log) {
    JsonNode get(String path) throws IOException, InterruptedException {
      var request = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + port + path)).build();
      try (HttpClient http = HttpClient.newHttpClient()) {
        var response = http.send(request, BodyHandlers.ofString());
        if (response.statusCode() != 200) {
          throw new IOException(path + " answered " + response.statusCode());
        }
        return new JsonMapper().readTree(response.body());
      }
    }

    /** SIGKILL: no shutdown hook, no goodbye to Kafka or PostgreSQL. */
    void kill() throws InterruptedException {
      process.destroyForcibly().waitFor();
    }

    /** STOP freezes it with every connection open, CONT lets it go on. */
    void signal(String name) throws IOException, InterruptedException {
      new ProcessBuilder("kill", "-" + name, "" + process.pid()).start().waitFor();
    }

    String logs() {
      try {
        return Files.readString(log);
      } catch (IOException e) {
        throw new UncheckedIOException(e);
      }
    }
  }

  App launch(String database, Map<String, String> environment) throws IOException {
    int port;
    try (ServerSocket free = new ServerSocket(0)) {
      port = free.getLocalPort();
    }
    Path log = Files.createTempFile("ledger", ".log");
    ProcessBuilder builder =
        new ProcessBuilder(
                Path.of(System.getProperty("java.home"), "bin", "java").toString(),
                "-XX:+UseSerialGC",
                "-XX:TieredStopAtLevel=1", // starts faster
                "-Xmx160m",
                "-cp",
                System.getProperty("java.class.path"),
                LedgerApplication.class.getName(),
                "--server.port=" + port)
            .redirectErrorStream(true)
            .redirectOutput(log.toFile());
    builder.environment().put("KAFKA_BROKERS", kafka.getBootstrapServers());
    builder.environment().put("LEDGER_DB_URL", url(database));
    builder.environment().put("LEDGER_DB_PASSWORD", POSTGRES.getPassword());
    builder.environment().putAll(environment);
    App app = new App(builder.start(), port, log);
    apps.add(app);
    return app;
  }

  App start() throws Exception {
    App app = launch(database, Map.of());
    until(app, "healthy", () -> app.get("/healthz") != null);
    return app;
  }

  /** Waits for a condition; an exception counts as "not yet". */
  void until(App app, String what, Callable<Boolean> condition) throws Exception {
    flush();
    long deadline = System.nanoTime() + PATIENCE.toNanos();
    String last = "false";
    while (System.nanoTime() < deadline) {
      try {
        if (condition.call()) {
          return;
        }
      } catch (Exception e) {
        last = e.toString();
      }
      Thread.sleep(50);
    }
    try {
      last += ", books: " + app.get("/v1/books");
    } catch (IOException e) {
      last += ", no books: " + e;
    }
    String logs = app.logs();
    fail(
        what
            + " did not happen: "
            + last
            + "\n"
            + logs.substring(Math.max(0, logs.length() - 4000)));
  }

  private String url(String database) {
    return "jdbc:postgresql://"
        + POSTGRES.getHost()
        + ":"
        + POSTGRES.getMappedPort(5432)
        + "/"
        + database;
  }

  Connection connect(String database) throws SQLException {
    return DriverManager.getConnection(
        url(database), POSTGRES.getUsername(), POSTGRES.getPassword());
  }

  String createDatabase() {
    String name = "ledger_" + DATABASES.incrementAndGet();
    try (Connection db = connect(POSTGRES.getDatabaseName());
        var s = db.createStatement()) {
      s.execute("create database " + name);
      return name;
    } catch (SQLException e) {
      throw new IllegalStateException("no database", e);
    }
  }

  void sql(String statement) throws SQLException {
    try (Connection db = connect(database);
        var s = db.createStatement()) {
      s.execute(statement);
    }
  }

  long number(String database, String query) throws SQLException {
    try (Connection db = connect(database);
        var s = db.createStatement();
        var rows = s.executeQuery(query)) {
      rows.next();
      return rows.getLong(1);
    }
  }

  Map<String, Long> balances(String database) throws SQLException {
    try (Connection db = connect(database);
        var s = db.createStatement();
        var rows =
            s.executeQuery(
                "select account_id, sum(amount_micros) from postings group by 1 having sum(amount_micros) <> 0")) {
      Map<String, Long> balances = new java.util.TreeMap<>();
      while (rows.next()) {
        balances.put(rows.getString(1), rows.getLong(2));
      }
      return balances;
    }
  }

  void raw(String topic, String key, byte[] payload) {
    sent.add(producer.send(new ProducerRecord<>(topic, key, payload)));
  }

  void send(Fact fact) {
    send(fact, null);
  }

  void send(Fact fact, String traceparent) {
    ProducerRecord<String, byte[]> record =
        switch (fact) {
          case Award a -> message(AWARDS, a.awardId(), encode(a));
          case Delivery d -> message(DELIVERIES, d.deviceId(), encode(d));
          case Manifest m -> message(MANIFESTS, m.eventId(), encode(m));
        };
    if (traceparent != null) {
      record.headers().add("traceparent", traceparent.getBytes(StandardCharsets.US_ASCII));
    }
    sent.add(producer.send(record));
  }

  /** Fails if Kafka did not take a message. */
  private void flush() throws Exception {
    for (Future<?> message : sent) {
      message.get(PATIENCE.toSeconds(), TimeUnit.SECONDS);
    }
    sent.clear();
  }

  private static ProducerRecord<String, byte[]> message(String topic, String key, Message message) {
    return new ProducerRecord<>(topic, key, message.toByteArray());
  }

  private static Meta meta(String messageId, long eventTimeUs) {
    return Meta.newBuilder().setMessageId(messageId).setEventTimeUs(eventTimeUs).build();
  }

  private static Message encode(Award a) {
    return io.vanja.ballast.contracts.market.v1.Award.newBuilder()
        .setMeta(meta(a.messageId(), a.periodStartUs()))
        .setAwardId(a.awardId())
        .setPeriodStartUs(a.periodStartUs())
        .setPeriodEndUs(a.periodEndUs())
        .setAwardedW(a.awardedW())
        .setAvailabilityPriceMicrosPerMwH(a.availabilityMicrosPerMwH())
        .setUtilisationPriceMicrosPerMwh(a.utilisationMicrosPerMwh())
        .setCurrency(a.currency())
        .build();
  }

  private static Message encode(Delivery d) {
    return DeliveryVerified.newBuilder()
        .setMeta(meta(d.messageId(), 0))
        .setEventId(d.eventId())
        .setAwardId(d.awardId())
        .setDeviceId(d.deviceId())
        .setOwedJ(d.owedJ())
        .setEvidenceJ(d.owedJ())
        .setMeteredJ(d.meteredJ())
        .setAcceptedJ(d.acceptedJ())
        .setVerdict(DeliveryVerdict.valueOf("DELIVERY_VERDICT_" + d.verdict()))
        .build();
  }

  private static Message encode(Manifest m) {
    return DeliveryManifest.newBuilder()
        .setMeta(meta(m.messageId(), m.eventTimeUs()))
        .setEventId(m.eventId())
        .setAwardId(m.awardId())
        .setDeliveries(m.deliveries())
        .setAcceptedJ(m.acceptedJ())
        .setDeliveriesSha256(m.sha256())
        .setArmedW(m.armedW())
        .build();
  }

  /** Everything ever written to ledger.postings.v1, duplicates included. */
  List<ConsumerRecord<String, byte[]>> published() {
    try (var consumer =
        new KafkaConsumer<>(
            Map.<String, Object>of("bootstrap.servers", kafka.getBootstrapServers()),
            new StringDeserializer(),
            new ByteArrayDeserializer())) {
      List<TopicPartition> partitions =
          consumer.partitionsFor(POSTINGS).stream()
              .map(p -> new TopicPartition(POSTINGS, p.partition()))
              .toList();
      consumer.assign(partitions);
      consumer.seekToBeginning(partitions);
      long end = consumer.endOffsets(partitions).values().stream().mapToLong(o -> o).sum();
      List<ConsumerRecord<String, byte[]>> records = new ArrayList<>();
      while (records.size() < end) {
        consumer.poll(Duration.ofSeconds(1)).forEach(records::add);
      }
      return records;
    }
  }

  static Posting posting(ConsumerRecord<String, byte[]> record) {
    try {
      return Posting.parseFrom(record.value());
    } catch (com.google.protobuf.InvalidProtocolBufferException e) {
      throw new AssertionError(e);
    }
  }

  /** Balances as a reader of the topic sees them: each posting_id counts once. */
  Map<String, Long> publishedBalances() {
    Map<String, Posting> byId =
        published().stream()
            .map(Stack::posting)
            .collect(Collectors.toMap(Posting::getPostingId, p -> p, (a, _) -> a));
    Map<String, Long> balances = new java.util.TreeMap<>();
    byId.values().forEach(p -> balances.merge(p.getAccountId(), p.getAmountMicros(), Long::sum));
    balances.values().removeIf(amount -> amount == 0);
    return balances;
  }

  /** Whether the ledger has committed the end of every topic it reads. */
  boolean allRead() throws Exception {
    try (Admin admin = Admin.create(Map.of("bootstrap.servers", kafka.getBootstrapServers()));
        var consumer =
            new KafkaConsumer<>(
                Map.<String, Object>of("bootstrap.servers", kafka.getBootstrapServers()),
                new StringDeserializer(),
                new ByteArrayDeserializer())) {
      var committed =
          admin
              .listConsumerGroupOffsets("ledger")
              .partitionsToOffsetAndMetadata()
              .get(10, TimeUnit.SECONDS);
      List<TopicPartition> partitions = new ArrayList<>();
      for (String topic : List.of(AWARDS, DELIVERIES, MANIFESTS)) {
        consumer
            .partitionsFor(topic)
            .forEach(p -> partitions.add(new TopicPartition(topic, p.partition())));
      }
      return consumer.endOffsets(partitions).entrySet().stream()
          .allMatch(end ->
              end.getValue() == 0
                  || (committed.get(end.getKey()) != null
                      && committed.get(end.getKey()).offset() == end.getValue()));
    }
  }

  /** The next ledger starts reading every topic from offset zero. No ledger may be running. */
  void rewind() throws Exception {
    try (Admin admin = Admin.create(Map.of("bootstrap.servers", kafka.getBootstrapServers()))) {
      long deadline = System.nanoTime() + PATIENCE.toNanos();
      while (true) {
        try {
          admin.deleteConsumerGroups(List.of("ledger")).all().get(10, TimeUnit.SECONDS);
          return;
        } catch (java.util.concurrent.ExecutionException e) {
          if (System.nanoTime() > deadline) {
            throw e;
          }
          Thread.sleep(200); // the group still remembers a killed member
        }
      }
    }
  }

  void close() throws InterruptedException {
    for (App app : apps) {
      app.kill();
      new File(app.log().toString()).delete();
    }
    producer.close();
    kafka.stop();
  }
}
