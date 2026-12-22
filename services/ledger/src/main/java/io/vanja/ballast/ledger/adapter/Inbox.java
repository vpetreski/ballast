package io.vanja.ballast.ledger.adapter;

import io.vanja.ballast.ledger.domain.Fact;
import io.vanja.ballast.ledger.domain.Ledger;
import java.util.ArrayList;
import java.util.List;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.context.annotation.Bean;
import org.springframework.kafka.annotation.KafkaListener;
import org.springframework.kafka.listener.CommonErrorHandler;
import org.springframework.kafka.listener.DefaultErrorHandler;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.util.backoff.FixedBackOff;

/**
 * Hands batches from Kafka to the ledger, one database transaction each. The offsets are committed
 * after it.
 */
@Component
class Inbox {
  static final String LISTENER = "facts";
  private static final Logger log = LoggerFactory.getLogger(Inbox.class);

  private final Ledger ledger;
  private final PostgresStore store;
  private final TransactionTemplate transaction;
  private final Tracing tracing;

  Inbox(Ledger ledger, PostgresStore store, TransactionTemplate transaction, Tracing tracing) {
    this.ledger = ledger;
    this.store = store;
    this.transaction = transaction;
    this.tracing = tracing;
  }

  @KafkaListener(
      id = LISTENER,
      idIsGroup = false,
      topics = {Decoder.AWARDS, Decoder.DELIVERIES, Decoder.MANIFESTS})
  void receive(List<ConsumerRecord<String, byte[]>> records) {
    try {
      tracing.linked(
          "settle", records, () -> transaction.executeWithoutResult(_ -> settle(records)));
    } catch (RuntimeException e) {
      log.error("a batch of {} messages failed and will be tried again", records.size(), e);
      throw e;
    }
  }

  private void settle(List<ConsumerRecord<String, byte[]>> records) {
    store.lock();
    List<Fact> facts = new ArrayList<>();
    for (var record : records) {
      try {
        facts.add(Decoder.decode(record.topic(), record.value()));
      } catch (IllegalArgumentException e) {
        log.atWarn()
            .addKeyValue("topic", record.topic())
            .addKeyValue("partition", record.partition())
            .addKeyValue("offset", record.offset())
            .addKeyValue("reason", e.getMessage())
            .log("message rejected");
        store.reject(record, String.valueOf(e.getMessage()));
      }
    }
    ledger.accept(facts);
  }

  /**
   * Tries for ever: whatever still fails here is a broken database, and skipping a batch would lose
   * money.
   */
  @Bean
  static CommonErrorHandler retryForever() {
    return new DefaultErrorHandler(new FixedBackOff(1_000, FixedBackOff.UNLIMITED_ATTEMPTS));
  }
}
