package io.vanja.ballast.ledger.domain;

import static io.vanja.ballast.ledger.domain.Fact.require;
import static io.vanja.ballast.ledger.domain.Fact.requireId;

import java.math.BigInteger;

/** What the operator bought: power for a period, and the two prices it pays. */
public record Award(
    String messageId,
    String awardId,
    long periodStartUs,
    long periodEndUs,
    long awardedW,
    long availabilityMicrosPerMwH,
    long utilisationMicrosPerMwh,
    String currency)
    implements Fact {
  private static final BigInteger WATT_MICROSECONDS_PER_MW_H =
      BigInteger.valueOf(1_000_000).multiply(BigInteger.valueOf(3_600_000_000L));

  public Award {
    requireId("message_id", messageId);
    requireId("award_id", awardId);
    require(periodStartUs >= 0 && periodStartUs < periodEndUs, "the period is empty or negative");
    require(awardedW >= 0, "awarded_w is negative");
    require(availabilityMicrosPerMwH >= 0 && utilisationMicrosPerMwh >= 0, "a price is negative");
    require(currency.matches("[A-Z]{3}"), "currency is not three capital letters");
    try {
      availabilityMicros(periodStartUs, periodEndUs, awardedW, availabilityMicrosPerMwH);
    } catch (ArithmeticException e) {
      throw new IllegalArgumentException("the availability payment does not fit 64 bits", e);
    }
  }

  /**
   * What standing ready for the whole period is worth, rounded down: never more than was sold, and
   * nothing for power that no home had confirmed.
   */
  long availabilityMicros(long armedW) {
    return availabilityMicros(
        periodStartUs, periodEndUs, Math.min(awardedW, armedW), availabilityMicrosPerMwH);
  }

  private static long availabilityMicros(long startUs, long endUs, long watts, long price) {
    return Shares.floor(WATT_MICROSECONDS_PER_MW_H, watts, endUs - startUs, price);
  }
}
