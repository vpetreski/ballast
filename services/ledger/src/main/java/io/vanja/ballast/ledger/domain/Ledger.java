package io.vanja.ballast.ledger.domain;

import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Optional;
import java.util.Set;
import java.util.SortedMap;
import java.util.SortedSet;
import java.util.TreeMap;
import java.util.TreeSet;

/**
 * Turns facts into balanced books.
 *
 * <p>It never asks "what changed?". It works out what the books should say from the facts it holds,
 * compares that with what they do say, and appends the difference: nothing, a new entry, or a
 * reversal and a new entry. Duplicates, reordering, replays and corrections are therefore the same
 * case.
 */
public final class Ledger {
  private final LedgerStore store;

  public Ledger(LedgerStore store) {
    this.store = store;
  }

  /** Must run inside one transaction, and never at the same time as another call. */
  public void accept(List<Fact> facts) {
    SortedSet<String> awards = new TreeSet<>();
    for (String eventId : store.keep(facts)) {
      store.outcome(eventId, settle(eventId, awards));
    }
    // Once per award, after all its events: standing ready is paid for the period, not per event.
    for (String awardId : awards) {
      Award award = store.award(awardId).orElseThrow();
      correct(
          new Scope.OfAward(awardId),
          Tariff.award(award, store.armedW(awardId), store.homes(awardId)),
          award.periodEndUs());
    }
  }

  private Outcome settle(String eventId, Set<String> awards) {
    Optional<Manifest> manifest = store.manifest(eventId);
    if (manifest.isEmpty()) {
      return new Outcome.Waiting("the manifest has not arrived");
    }
    Optional<Award> award = store.award(manifest.get().awardId());
    if (award.isEmpty()) {
      return new Outcome.Waiting("award " + manifest.get().awardId() + " has not arrived");
    }
    List<Delivery> deliveries = store.deliveries(eventId);
    return switch (manifest.get().reconcile(deliveries)) {
      case Outcome.Waiting waiting -> waiting;
      case Outcome.Parked parked -> parked;
      case Outcome.Settled settled -> {
        try {
          book(award.get(), manifest.get(), deliveries, awards);
          yield settled;
        } catch (ArithmeticException e) {
          yield new Outcome.Parked("an amount does not fit 64 bits");
        }
      }
    };
  }

  /** Books the event and names the awards whose homes it changed. */
  private void book(Award award, Manifest manifest, List<Delivery> deliveries, Set<String> awards) {
    SortedMap<String, Standing> homes = new TreeMap<>();
    deliveries.forEach(d -> homes.put(d.deviceId(), Standing.of(d.verdict())));
    correct(
        new Scope.OfEvent(manifest.eventId()),
        Tariff.event(award, manifest, deliveries), // may overflow, so it comes before any write
        manifest.eventTimeUs());
    store
        .enrol(manifest.eventId(), award.awardId(), manifest.armedW(), homes)
        .ifPresent(awards::add);
    awards.add(award.awardId());
  }

  /** Makes the books say exactly this about the scope. */
  private void correct(Scope scope, List<Draft> wanted, long eventTimeUs) {
    List<Entry.Header> history = store.history(scope);
    List<Entry> additions = new ArrayList<>();
    Set<String> standing = new LinkedHashSet<>();
    for (Entry.Header header : history) {
      if (header.reversed()) {
        continue;
      }
      if (wanted.stream().anyMatch(d -> d.digest().equals(header.digest()))) {
        standing.add(header.digest());
      } else {
        additions.add(store.entry(header.entryId()).reversal(eventTimeUs));
      }
    }
    for (Draft draft : wanted) {
      if (!standing.contains(draft.digest())) {
        additions.add(Entry.book(draft, history));
      }
    }
    if (!additions.isEmpty()) {
      store.append(additions);
    }
  }
}
