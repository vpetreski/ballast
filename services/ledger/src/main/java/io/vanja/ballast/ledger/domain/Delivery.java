package io.vanja.ballast.ledger.domain;

import static io.vanja.ballast.ledger.domain.Fact.require;
import static io.vanja.ballast.ledger.domain.Fact.requireId;

/** The verdict on one home for one event. */
public record Delivery(
    String messageId,
    String eventId,
    String awardId,
    String deviceId,
    long owedJ,
    long meteredJ,
    long acceptedJ,
    Verdict verdict)
    implements Fact {
  public Delivery {
    requireId("message_id", messageId);
    requireId("event_id", eventId);
    requireId("award_id", awardId);
    requireId("device_id", deviceId);
    require(owedJ >= 0 && meteredJ >= 0 && acceptedJ >= 0, "an energy is negative");
  }
}
