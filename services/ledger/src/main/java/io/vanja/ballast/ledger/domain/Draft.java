package io.vanja.ballast.ledger.domain;

import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.stream.Collectors;

/** What an entry says, before it has a place in the books. Cannot exist unbalanced. */
public record Draft(
    Scope scope,
    Kind kind,
    String awardId,
    long eventTimeUs,
    String currency,
    List<Posting> postings) {
  public Draft {
    postings = List.copyOf(postings);
    BigInteger sum =
        postings.stream()
            .map(p -> BigInteger.valueOf(p.amountMicros()))
            .reduce(BigInteger.ZERO, BigInteger::add);
    if (sum.signum() != 0) {
      throw new IllegalArgumentException(kind + " of " + scope.id() + " is off by " + sum);
    }
  }

  /** Names the content: two drafts with the same digest move the same money for the same reason. */
  public String digest() {
    String text =
        postings.stream()
            .map(p -> p.accountId() + " " + p.amountMicros() + "\n")
            .sorted()
            .collect(Collectors.joining("", kind + " " + awardId + " " + currency + "\n", ""));
    return Sha256.hex(text.getBytes(StandardCharsets.UTF_8)).substring(0, 16);
  }
}
