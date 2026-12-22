package io.vanja.ballast.ledger.domain;

/**
 * How a home came out of the events of an award. The worst one counts, so the order is part of the
 * rule.
 */
public enum Standing {
  GOOD,
  DISPUTED,
  ABSENT;

  static Standing of(Verdict verdict) {
    return switch (verdict) {
      case DELIVERED, SHORT -> GOOD;
      case DISPUTED -> DISPUTED;
      case ABSENT -> ABSENT;
    };
  }
}
