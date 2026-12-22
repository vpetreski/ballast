package io.vanja.ballast.ledger.adapter;

import com.google.protobuf.Timestamp;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import io.vanja.ballast.contracts.common.v1.Meta;
import io.vanja.ballast.contracts.ledger.v1.PostingKind;
import io.vanja.ballast.ledger.domain.Draft;
import io.vanja.ballast.ledger.domain.Entry;
import io.vanja.ballast.ledger.domain.Kind;
import io.vanja.ballast.ledger.domain.Posting;
import io.vanja.ballast.ledger.domain.Scope;
import java.nio.charset.StandardCharsets;
import java.time.Clock;
import java.time.Instant;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import org.apache.kafka.clients.producer.ProducerRecord;
import org.jspecify.annotations.Nullable;
import org.springframework.jdbc.core.simple.JdbcClient;
import org.springframework.kafka.core.KafkaTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionTemplate;

/**
 * Messages are written in the transaction that books them and sent afterwards. A crash between
 * sending and deleting sends them again with the same key and the same posting_id, which every
 * reader ignores.
 */
@Component
class Outbox {
  static final String POSTINGS = "ledger.postings.v1";
  private static final int BATCH = 1_000;

  private record Message(long id, ProducerRecord<String, byte[]> record) {}

  private final JdbcClient jdbc;
  private final KafkaTemplate<String, byte[]> kafka;
  private final TransactionTemplate transaction;
  private final Clock clock;
  private final Tracing tracing;
  private final Counter booked;

  Outbox(
      JdbcClient jdbc,
      KafkaTemplate<String, byte[]> kafka,
      TransactionTemplate transaction,
      Clock clock,
      Tracing tracing,
      MeterRegistry metrics) {
    this.jdbc = jdbc;
    this.kafka = kafka;
    this.transaction = transaction;
    this.clock = clock;
    this.tracing = tracing;
    this.booked = metrics.counter("ledger.postings.booked");
  }

  void queue(List<Entry> entries) {
    Instant now = clock.instant();
    List<String> keys = new ArrayList<>();
    List<byte[]> payloads = new ArrayList<>();
    for (Entry entry : entries) {
      for (Posting posting : entry.content().postings()) {
        keys.add(posting.accountId() + "/" + entry.postingId(posting));
        payloads.add(message(entry, posting, now).toByteArray());
      }
    }
    jdbc.sql(
            """
            insert into outbox (message_key, payload, traceparent)
            select message_key, payload, ? from unnest(?::text[], ?::bytea[]) as t (message_key, payload)
            """)
        .params(tracing.traceparent(), keys.toArray(String[]::new), payloads.toArray(byte[][]::new))
        .update();
    booked.increment(keys.size());
  }

  @Scheduled(fixedDelay = 200)
  void publish() {
    int sent;
    do {
      sent = transaction.execute(_ -> publishBatch());
    } while (sent == BATCH);
  }

  private int publishBatch() {
    List<Message> messages =
        jdbc.sql("select * from outbox order by id limit ? for update skip locked")
            .param(BATCH)
            .query((row, _) ->
                new Message(
                    row.getLong("id"),
                    record(
                        row.getString("message_key"),
                        row.getBytes("payload"),
                        row.getString("traceparent"))))
            .list();
    if (messages.isEmpty()) {
      return 0;
    }
    CompletableFuture.allOf(
            messages.stream().map(m -> kafka.send(m.record())).toArray(CompletableFuture[]::new))
        .join();
    return jdbc.sql("delete from outbox where id = any(?::bigint[])")
        .params((Object) messages.stream().map(Message::id).toArray(Long[]::new))
        .update();
  }

  private static ProducerRecord<String, byte[]> record(
      String key, byte[] payload, @Nullable String traceparent) {
    var record = new ProducerRecord<>(POSTINGS, key, payload);
    if (traceparent != null) {
      record.headers().add("traceparent", traceparent.getBytes(StandardCharsets.US_ASCII));
    }
    return record;
  }

  private static io.vanja.ballast.contracts.ledger.v1.Posting message(
      Entry entry, Posting posting, Instant now) {
    Draft content = entry.content();
    String postingId = entry.postingId(posting);
    return io.vanja.ballast.contracts.ledger.v1.Posting.newBuilder()
        .setMeta(
            Meta.newBuilder()
                .setMessageId(postingId)
                .setEventTimeUs(content.eventTimeUs())
                .setProducedAt(
                    Timestamp.newBuilder().setSeconds(now.getEpochSecond()).setNanos(now.getNano()))
                .setProducer("ledger"))
        .setPostingId(postingId)
        .setEntryId(entry.entryId())
        .setAccountId(posting.accountId())
        .setKind(kind(content.kind()))
        .setAmountMicros(posting.amountMicros())
        .setCurrency(content.currency())
        .setAwardId(content.awardId())
        .setEventId(content.scope() instanceof Scope.OfEvent(String event) ? event : "")
        .setReversesEntryId(entry.reverses().orElse(""))
        .build();
  }

  private static PostingKind kind(Kind kind) {
    return switch (kind) {
      case AVAILABILITY -> PostingKind.POSTING_KIND_AVAILABILITY;
      case UTILISATION -> PostingKind.POSTING_KIND_UTILISATION;
      case PENALTY -> PostingKind.POSTING_KIND_PENALTY;
      case FEE -> PostingKind.POSTING_KIND_FEE;
      case REVERSAL -> PostingKind.POSTING_KIND_REVERSAL;
    };
  }
}
