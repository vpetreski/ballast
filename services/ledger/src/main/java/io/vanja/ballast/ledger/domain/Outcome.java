package io.vanja.ballast.ledger.domain;

/** Where an event stands after everything that has arrived so far. */
public sealed interface Outcome {
  /** Something has not arrived yet. */
  record Waiting(String reason) implements Outcome {}

  /** What arrived contradicts the manifest. Nothing is booked until a later fact resolves it. */
  record Parked(String reason) implements Outcome {}

  record Settled() implements Outcome {}
}
