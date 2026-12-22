package io.vanja.ballast.ledger.domain;

import java.util.List;
import java.util.Optional;
import java.util.Set;
import java.util.SortedMap;

/** What the ledger needs from a database. All calls between two commits see each other's writes. */
public interface LedgerStore {
  /**
   * Keeps the facts it has not seen, in this order, and returns the events whose outcome may now be
   * different: those the new deliveries and manifests are about, and those whose manifest names a
   * new award.
   */
  Set<String> keep(List<Fact> facts);

  /** The newest award with this id. */
  Optional<Award> award(String awardId);

  /** The newest manifest of the event. */
  Optional<Manifest> manifest(String eventId);

  /** The newest delivery of each home for the event. */
  List<Delivery> deliveries(String eventId);

  void outcome(String eventId, Outcome outcome);

  /**
   * Records which homes an event proved to be on an award, instead of what it said before. Returns
   * the award it named before.
   */
  Optional<String> enrol(String eventId, String awardId, SortedMap<String, Standing> homes);

  /** The homes of an award, each with its worst standing in any settled event. */
  SortedMap<String, Standing> homes(String awardId);

  /** Every entry ever booked for the scope, except reversals. */
  List<Entry.Header> history(Scope scope);

  Entry entry(String entryId);

  /** Adds the entries to the books and queues their postings for publication, both or neither. */
  void append(List<Entry> entries);
}
