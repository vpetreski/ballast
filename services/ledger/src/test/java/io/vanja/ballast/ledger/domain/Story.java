package io.vanja.ballast.ledger.domain;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Deque;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.TreeMap;

/** A random but consistent story: awards, events, deliveries and the manifests that match them. */
public final class Story {
  private final Random random;
  private final String name;
  private final List<Fact> facts = new ArrayList<>();
  private int messages;

  private Story(String name, Random random) {
    this.name = name;
    this.random = random;
  }

  /** What dispatch and market would send, each topic in the order written. */
  static List<Fact> tell(Random random, int eventsPerAward, boolean corrected) {
    return tell("a", random, eventsPerAward, corrected);
  }

  /** Stories with different names can share one ledger. */
  public static List<Fact> tell(String name, Random random, int eventsPerAward, boolean corrected) {
    var story = new Story(name, random);
    int awards = 1 + random.nextInt(2);
    for (int a = 1; a <= awards; a++) {
      story.award(name + "-award-" + a, eventsPerAward, corrected);
    }
    return List.copyOf(story.facts);
  }

  private void award(String awardId, int events, boolean corrected) {
    price(awardId);
    for (int e = 1; e <= events; e++) {
      String eventId = awardId + "-event-" + e;
      Map<String, Delivery> homes = new LinkedHashMap<>();
      // Ids of different lengths, so that sorting ids and sorting lines disagree.
      for (int home = 1; home <= 12; home++) {
        if (random.nextInt(4) > 0) {
          homes.put("home-" + home, delivery(eventId, awardId, "home-" + home));
        }
      }
      facts.addAll(homes.values());
      facts.add(manifest(eventId, awardId, homes.values()));
      for (int c = corrected ? random.nextInt(4) : 0; c > 0; c--) {
        for (String home : List.copyOf(homes.keySet())) {
          if (random.nextInt(3) == 0) {
            // Sometimes the correction goes back to what was said first.
            Delivery next =
                random.nextBoolean() ? delivery(eventId, awardId, home) : again(homes.get(home));
            homes.put(home, next);
            facts.add(next);
          }
        }
        facts.add(manifest(eventId, awardId, homes.values()));
      }
      if (corrected && random.nextInt(3) == 0) {
        // A wrong manifest, and then the right one once more, word for word.
        Fact right = facts.getLast();
        facts.add(manifest(eventId, awardId, List.of()));
        facts.add(right);
      }
    }
    if (corrected && random.nextInt(4) == 0) {
      price(awardId);
    }
  }

  private String messageId() {
    return name + "-message-" + ++messages;
  }

  private void price(String awardId) {
    long start = random.nextInt(1_000) * 1_000_000L;
    facts.add(
        new Award(
            messageId(),
            awardId,
            start,
            start + 1 + random.nextInt(14_400) * 1_000_000L,
            random.nextInt(40_000_000),
            random.nextInt(100_000_000),
            random.nextInt(1_000_000_000),
            "ISL"));
  }

  private Delivery delivery(String eventId, String awardId, String home) {
    long owed = random.nextInt(3_000_000);
    return switch (random.nextInt(4)) {
      case 0 ->
          new Delivery(messageId(), eventId, awardId, home, owed, owed, owed, Verdict.DELIVERED);
      case 1 ->
          new Delivery(
              messageId(), eventId, awardId, home, owed, owed / 3, owed / 3, Verdict.SHORT);
      case 2 -> new Delivery(messageId(), eventId, awardId, home, owed, 0, 0, Verdict.ABSENT);
      default ->
          new Delivery(messageId(), eventId, awardId, home, owed, owed / 2, 0, Verdict.DISPUTED);
    };
  }

  private Delivery again(Delivery d) {
    return new Delivery(
        messageId(),
        d.eventId(),
        d.awardId(),
        d.deviceId(),
        d.owedJ(),
        d.meteredJ(),
        d.acceptedJ(),
        d.verdict());
  }

  public static Manifest manifest(
      String messageId, String eventId, String awardId, Collection<Delivery> homes, long armedW) {
    return new Manifest(
        messageId,
        eventId,
        awardId,
        0,
        homes.size(),
        homes.stream().mapToLong(Delivery::acceptedJ).sum(),
        Manifest.hash(List.copyOf(homes)),
        armedW);
  }

  private Manifest manifest(String eventId, String awardId, Collection<Delivery> homes) {
    // Sometimes more than was sold, sometimes less.
    return manifest(messageId(), eventId, awardId, homes, random.nextInt(40_000_000));
  }

  /**
   * The same messages as Kafka may deliver them: messages with one key keep their order, everything
   * else is shuffled, a sender that crashed may repeat its last messages in their order, and the
   * batches are cut anywhere.
   */
  public static List<List<Fact>> arrive(Random random, List<Fact> facts) {
    Map<String, List<Fact>> byKey = new LinkedHashMap<>();
    for (Fact fact : facts) {
      String key =
          switch (fact) {
            case Award a -> "award " + a.awardId();
            case Delivery d -> "delivery " + d.deviceId();
            case Manifest m -> "manifest " + m.eventId();
          };
      byKey.computeIfAbsent(key, _ -> new ArrayList<>()).add(fact);
    }
    List<Deque<Fact>> queues = new ArrayList<>();
    for (List<Fact> said : byKey.values()) {
      Deque<Fact> queue = new ArrayDeque<>();
      for (int n = 0; n < said.size(); n++) {
        queue.add(said.get(n));
        if (random.nextInt(4) == 0) {
          queue.addAll(said.subList(random.nextInt(n + 1), n + 1));
        }
      }
      queues.add(queue);
    }
    List<List<Fact>> batches = new ArrayList<>();
    List<Fact> batch = new ArrayList<>();
    while (!queues.isEmpty()) {
      int next = random.nextInt(queues.size());
      batch.add(queues.get(next).removeFirst());
      if (queues.get(next).isEmpty()) {
        queues.remove(next);
      }
      if (random.nextInt(5) == 0) {
        batches.add(batch);
        batch = new ArrayList<>();
      }
    }
    batches.add(batch);
    return batches;
  }

  /** What the facts leave on every account when nothing is late, doubled or in the way. */
  public static Map<String, Long> expected(List<Fact> facts) {
    MemoryStore books = new MemoryStore();
    new Ledger(books).accept(facts);
    return balances(books.journal.values());
  }

  static Map<String, Long> balances(Collection<Entry> entries) {
    Map<String, Long> balances = new TreeMap<>();
    for (Entry entry : entries) {
      for (Posting posting : entry.content().postings()) {
        balances.merge(posting.accountId(), posting.amountMicros(), Long::sum);
      }
    }
    balances.values().removeIf(amount -> amount == 0);
    return balances;
  }
}
