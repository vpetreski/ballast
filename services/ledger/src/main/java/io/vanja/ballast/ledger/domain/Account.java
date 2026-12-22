package io.vanja.ballast.ledger.domain;

public sealed interface Account {
  /** The grid operator, who buys. */
  record Operator() implements Account {}

  /** Ballast itself, which keeps a fee. */
  record Platform() implements Account {}

  record Member(String deviceId) implements Account {}

  /** Money set aside for a home while its delivery is disputed. */
  record Held(String deviceId) implements Account {}

  default String id() {
    return switch (this) {
      case Operator _ -> "operator";
      case Platform _ -> "platform";
      case Member(String device) -> "member:" + device;
      case Held(String device) -> "held:" + device;
    };
  }
}
