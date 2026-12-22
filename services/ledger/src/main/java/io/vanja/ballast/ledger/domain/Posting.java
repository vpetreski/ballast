package io.vanja.ballast.ledger.domain;

/** One side of an entry. Positive credits the account, negative debits it. */
public record Posting(String accountId, long amountMicros) {}
