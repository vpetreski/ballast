package io.vanja.ballast.ledger.domain;

/** What an entry is about. At most one entry of each kind stands per scope. */
public sealed interface Scope {
  String id();

  record OfAward(String id) implements Scope {}

  record OfEvent(String id) implements Scope {}
}
