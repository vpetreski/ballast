package io.vanja.ballast.ledger.domain;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.Set;
import java.util.function.Consumer;
import java.util.stream.Collectors;
import org.junit.jupiter.api.Test;

/**
 * Hand-written properties: each runs on many seeded random stories, and a failure names its seed.
 */
class LedgerPropertyTest {
  private static final int STORIES = 2_000;

  @Test
  void anyOrderAndDuplicationGivesTheSameJournal() {
    forEachStory(random -> {
      List<Fact> facts = Story.tell(random, 1, false);
      assertEquals(
          Set.copyOf(settle(random, facts).journal.values()),
          Set.copyOf(settle(random, facts).journal.values()));
    });
  }

  @Test
  void withSharedAwardsAndCorrectionsAnyOrderGivesTheSameBalancesAndTheSameStandingEntries() {
    forEachStory(random -> {
      List<Fact> facts = Story.tell(random, 1 + random.nextInt(3), true);
      MemoryStore one = settle(random, facts);
      MemoryStore other = settle(random, facts);
      assertEquals(Story.balances(one.journal.values()), Story.balances(other.journal.values()));
      assertEquals(standing(one), standing(other));
    });
  }

  @Test
  void everyEntrySumsToZeroAndEveryEventSettles() {
    forEachStory(random -> {
      MemoryStore books = settle(random, Story.tell(random, 2, true));
      for (Entry entry : books.journal.values()) {
        assertEquals(0, entry.content().postings().stream().mapToLong(Posting::amountMicros).sum());
      }
      for (Outcome outcome : books.outcomes.values()) {
        assertEquals(new Outcome.Settled(), outcome);
      }
    });
  }

  @Test
  void replayChangesNothing() {
    forEachStory(random -> {
      List<Fact> facts = Story.tell(random, 2, true);
      MemoryStore books = settle(random, facts);
      Set<String> before = Set.copyOf(books.journal.keySet());
      new Ledger(books).accept(facts);
      assertEquals(before, books.journal.keySet());
    });
  }

  /**
   * The database is lost, the topics are not: readers keep the postings of both lives, each id
   * once.
   */
  @Test
  void aRebuildInAnotherOrderAddsNothingToWhatReadersAlreadyHave() {
    forEachStory(random -> {
      List<Fact> facts = Story.tell(random, 1 + random.nextInt(3), true);
      Map<String, Entry> published = new HashMap<>(settle(random, facts).journal);
      Map<String, Long> before = Story.balances(published.values());
      settle(random, facts)
          .journal
          .forEach((id, entry) -> {
            Entry known = published.put(id, entry);
            assertTrue(
                known == null || sides(known).equals(sides(entry)),
                () -> id + " was published with other amounts");
          });
      assertEquals(before, Story.balances(published.values()));
    });
  }

  @Test
  void aCorrectionLeavesWhatTheCorrectedFactsAloneWouldHaveLeft() {
    forEachStory(random -> {
      List<Fact> facts = Story.tell(random, 2, true);
      MemoryStore corrected = new MemoryStore();
      Ledger ledger = new Ledger(corrected);
      facts.forEach(fact -> ledger.accept(List.of(fact))); // every version settles on the way
      MemoryStore direct = new MemoryStore();
      new Ledger(direct).accept(facts); // one batch: only the newest versions are ever looked at
      assertEquals(
          Story.balances(direct.journal.values()), Story.balances(corrected.journal.values()));
      assertTrue(direct.journal.values().stream().allMatch(e -> e.reverses().isEmpty()));
    });
  }

  /**
   * An award of 4 kW for an hour at 1 a megawatt and hour is worth 4,000 if all of it was armed.
   */
  @Test
  void standingReadyIsPaidForTheLeastThatWasArmedInAnyEventWhateverComesFirst() {
    forEachStory(random -> {
      List<Fact> facts = new ArrayList<>();
      facts.add(new Award("m", "award", 0, 3_600_000_000L, 4_000, 1_000_000, 0, "ISL"));
      long least = 4_000;
      for (int e = random.nextInt(4); e >= 0; e--) {
        String event = "event-" + e;
        Delivery home = new Delivery("d" + e, event, "award", "home-1", 9, 9, 9, Verdict.DELIVERED);
        facts.add(home);
        long armed = 0;
        for (int version = random.nextInt(3); version >= 0; version--) { // the last one counts
          armed = random.nextInt(6_000);
          facts.add(Story.manifest("m" + e + "-" + version, event, "award", List.of(home), armed));
        }
        least = Math.min(least, armed);
      }
      long paid =
          Story.balances(settle(random, facts).journal.values()).getOrDefault("operator", 0L);
      assertEquals(-least, paid);
    });
  }

  @Test
  void theRightManifestSentAgainRepairsAParkedEvent() {
    var home = new Delivery("d", "event", "award", "home-1", 100, 100, 100, Verdict.DELIVERED);
    var right = Story.manifest("m", "event", "award", List.of(home), 4_000);
    var wrong = new Manifest("m2", "event", "award", 0, 1, 101, right.sha256(), 4_000);
    var store = new MemoryStore();
    var ledger = new Ledger(store);
    ledger.accept(List.of(home, wrong, right, wrong));
    assertInstanceOf(Outcome.Waiting.class, store.outcomes.get("event"));
    ledger.accept(List.of(new Award("a", "award", 0, 3_600_000_000L, 4_000, 1, 1, "ISL")));
    assertInstanceOf(Outcome.Parked.class, store.outcomes.get("event"));
    ledger.accept(List.of(right));
    assertInstanceOf(Outcome.Settled.class, store.outcomes.get("event"));
  }

  @Test
  void aManifestThatDoesNotMatchPaysNobody() {
    forEachStory(random -> {
      Delivery honest =
          new Delivery("m1", "event", "award", "home-1", 100, 100, 100, Verdict.DELIVERED);
      Manifest good = Story.manifest("m2", "event", "award", List.of(honest), 4_000);
      Manifest bad =
          switch (random.nextInt(4)) {
            case 0 -> new Manifest("m2", "event", "award", 0, 0, 100, good.sha256(), 4_000);
            case 1 -> new Manifest("m2", "event", "award", 0, 1, 101, good.sha256(), 4_000);
            case 2 -> new Manifest("m2", "event", "award", 0, 1, 100, "0".repeat(64), 4_000);
            default -> new Manifest("m2", "event", "other", 0, 1, 100, good.sha256(), 4_000);
          };
      MemoryStore books = new MemoryStore();
      Ledger ledger = new Ledger(books);
      ledger.accept(
          List.of(
              new Award("m3", "award", 0, 1_000_000, 4_000, 10, 1_000_000, "ISL"),
              new Award("m4", "other", 0, 1_000_000, 4_000, 10, 1_000_000, "ISL"),
              honest,
              bad));
      assertTrue(books.outcomes.get("event") instanceof Outcome.Parked);
      assertTrue(books.journal.isEmpty());

      ledger.accept(List.of(Story.manifest("m5", "event", "award", List.of(honest), 4_000)));
      assertEquals(new Outcome.Settled(), books.outcomes.get("event"));
    });
  }

  private static void forEachStory(Consumer<Random> property) {
    for (long seed = 0; seed < STORIES; seed++) {
      try {
        property.accept(new Random(seed));
      } catch (AssertionError | RuntimeException e) {
        throw new AssertionError("fails for seed " + seed + ": " + e.getMessage(), e);
      }
    }
  }

  private static MemoryStore settle(Random random, List<Fact> facts) {
    MemoryStore books = new MemoryStore();
    Ledger ledger = new Ledger(books);
    Story.arrive(random, facts).forEach(ledger::accept);
    return books;
  }

  /** What the uncancelled entries say. */
  private static Set<Set<Posting>> standing(MemoryStore books) {
    Set<String> cancelled =
        books.journal.values().stream()
            .flatMap(e -> e.reverses().stream())
            .collect(Collectors.toSet());
    return books.journal.values().stream()
        .filter(e -> e.reverses().isEmpty() && !cancelled.contains(e.entryId()))
        .map(LedgerPropertyTest::sides)
        .collect(Collectors.toSet());
  }

  private static Set<Posting> sides(Entry entry) {
    return new HashSet<>(entry.content().postings());
  }
}
