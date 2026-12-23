package io.vanja.ballast.ledger.domain;

import static io.vanja.ballast.ledger.domain.Fact.require;
import static io.vanja.ballast.ledger.domain.Fact.requireId;

import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.stream.Collectors;

/**
 * The list of deliveries that dispatch says it sent for an event, as a count, a sum and a hash. And
 * the power that stood ready when the event began.
 */
public record Manifest(
    String messageId,
    String eventId,
    String awardId,
    long eventTimeUs,
    int deliveries,
    long acceptedJ,
    String sha256,
    long armedW)
    implements Fact {
  public Manifest {
    requireId("message_id", messageId);
    requireId("event_id", eventId);
    requireId("award_id", awardId);
    require(deliveries >= 0 && acceptedJ >= 0 && armedW >= 0, "a total is negative");
    require(sha256.matches("[0-9a-f]{64}"), "deliveries_sha256 is not a lowercase SHA-256");
  }

  /** Compares the list with what arrived: the newest delivery of each home. */
  Outcome reconcile(List<Delivery> arrived) {
    if (arrived.size() < deliveries) {
      return new Outcome.Waiting(arrived.size() + " of " + deliveries + " deliveries arrived");
    }
    if (arrived.size() > deliveries) {
      return new Outcome.Parked(
          arrived.size() + " deliveries arrived, the manifest lists " + deliveries);
    }
    if (!arrived.stream().allMatch(d -> d.awardId().equals(awardId))) {
      return new Outcome.Parked("a delivery names another award than the manifest");
    }
    BigInteger sum =
        arrived.stream()
            .map(d -> BigInteger.valueOf(d.acceptedJ()))
            .reduce(BigInteger.ZERO, BigInteger::add);
    if (!sum.equals(BigInteger.valueOf(acceptedJ))) {
      return new Outcome.Parked("accepted " + sum + " J, the manifest says " + acceptedJ + " J");
    }
    if (!hash(arrived).equals(sha256)) {
      return new Outcome.Parked("count and sum agree, the hash of the deliveries does not");
    }
    return new Outcome.Settled();
  }

  /**
   * Sorts whole lines, not ids: "home-10:..." comes before "home-1:..." because '0' sorts before
   * ':'.
   */
  static String hash(List<Delivery> deliveries) {
    String lines =
        deliveries.stream()
            .map(d -> d.deviceId() + ":" + d.acceptedJ() + "\n")
            .sorted()
            .collect(Collectors.joining());
    return Sha256.hex(lines.getBytes(StandardCharsets.US_ASCII));
  }
}
