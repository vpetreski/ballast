package io.vanja.ballast.ledger.domain;

import java.util.List;
import java.util.Locale;
import java.util.Optional;

/**
 * A line of the journal. Never changed and never removed; a mistake is cancelled by a second entry.
 */
public record Entry(String entryId, Draft content, Optional<String> reverses) {

  /** The entry's name in the journal's history of its scope, without its postings. */
  public record Header(String entryId, Kind kind, String digest, boolean reversed) {}

  /**
   * The id depends only on what the entry says and on how often the books have said it before,
   * never on how the books got here. So a ledger rebuilt from the topics, in another order, may
   * take other detours, but every detour is an entry with its reversal, and what stands at the end
   * has an id that was either published before with the same content or cancels out.
   */
  static Entry book(Draft draft, List<Header> history) {
    String digest = draft.digest();
    long before =
        history.stream().filter(h -> h.kind() == draft.kind() && h.digest().equals(digest)).count();
    String kind = draft.kind().name().toLowerCase(Locale.ROOT);
    return new Entry(
        draft.scope().id() + "." + kind + "." + digest + "." + before, draft, Optional.empty());
  }

  /** The same posting has the same id in every rebuild of the books. */
  public String postingId(Posting posting) {
    return entryId + ":" + posting.accountId();
  }

  Entry reversal(long eventTimeUs) {
    List<Posting> opposite =
        content.postings().stream()
            .map(p -> new Posting(p.accountId(), Math.negateExact(p.amountMicros())))
            .toList();
    return new Entry(
        entryId + ".reversal",
        new Draft(
            content.scope(),
            Kind.REVERSAL,
            content.awardId(),
            eventTimeUs,
            content.currency(),
            opposite),
        Optional.of(entryId));
  }
}
