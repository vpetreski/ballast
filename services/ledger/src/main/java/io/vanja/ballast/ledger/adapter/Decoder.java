package io.vanja.ballast.ledger.adapter;

import com.google.protobuf.InvalidProtocolBufferException;
import io.vanja.ballast.contracts.dispatch.v1.DeliveryManifest;
import io.vanja.ballast.contracts.dispatch.v1.DeliveryVerdict;
import io.vanja.ballast.contracts.dispatch.v1.DeliveryVerified;
import io.vanja.ballast.ledger.domain.Award;
import io.vanja.ballast.ledger.domain.Delivery;
import io.vanja.ballast.ledger.domain.Fact;
import io.vanja.ballast.ledger.domain.Manifest;
import io.vanja.ballast.ledger.domain.Verdict;

/**
 * From contract messages to facts. Throws IllegalArgumentException for a message that can never be
 * used.
 */
final class Decoder {
  static final String AWARDS = "market.awards.v1";
  static final String DELIVERIES = "delivery.verified.v1";
  static final String MANIFESTS = "delivery.manifest.v1";

  private Decoder() {}

  static Fact decode(String topic, byte[] payload) {
    if (payload == null) {
      throw new IllegalArgumentException("the message is empty");
    }
    try {
      return switch (topic) {
        case AWARDS -> award(io.vanja.ballast.contracts.market.v1.Award.parseFrom(payload));
        case DELIVERIES -> delivery(DeliveryVerified.parseFrom(payload));
        case MANIFESTS -> manifest(DeliveryManifest.parseFrom(payload));
        default -> throw new IllegalArgumentException("nobody reads topic " + topic);
      };
    } catch (InvalidProtocolBufferException e) {
      throw new IllegalArgumentException("not a protobuf message of this topic", e);
    }
  }

  private static Fact award(io.vanja.ballast.contracts.market.v1.Award a) {
    return new Award(
        a.getMeta().getMessageId(),
        a.getAwardId(),
        a.getPeriodStartUs(),
        a.getPeriodEndUs(),
        a.getAwardedW(),
        a.getAvailabilityPriceMicrosPerMwH(),
        a.getUtilisationPriceMicrosPerMwh(),
        a.getCurrency());
  }

  private static Fact delivery(DeliveryVerified d) {
    return new Delivery(
        d.getMeta().getMessageId(),
        d.getEventId(),
        d.getAwardId(),
        d.getDeviceId(),
        d.getOwedJ(),
        d.getMeteredJ(),
        d.getAcceptedJ(),
        verdict(d.getVerdict()));
  }

  private static Verdict verdict(DeliveryVerdict verdict) {
    return switch (verdict) {
      case DELIVERY_VERDICT_DELIVERED -> Verdict.DELIVERED;
      case DELIVERY_VERDICT_SHORT -> Verdict.SHORT;
      case DELIVERY_VERDICT_ABSENT -> Verdict.ABSENT;
      case DELIVERY_VERDICT_DISPUTED -> Verdict.DISPUTED;
      case DELIVERY_VERDICT_UNSPECIFIED, UNRECOGNIZED ->
          throw new IllegalArgumentException("the verdict is unknown");
    };
  }

  private static Fact manifest(DeliveryManifest m) {
    return new Manifest(
        m.getMeta().getMessageId(),
        m.getEventId(),
        m.getAwardId(),
        m.getMeta().getEventTimeUs(),
        m.getDeliveries(),
        m.getAcceptedJ(),
        m.getDeliveriesSha256(),
        m.getArmedW());
  }
}
