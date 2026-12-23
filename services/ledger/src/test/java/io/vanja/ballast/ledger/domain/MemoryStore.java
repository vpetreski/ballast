package io.vanja.ballast.ledger.domain;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.SortedMap;
import java.util.TreeMap;
import java.util.stream.Stream;

/** The store's contract in a few lines, so that thousands of random stories run in a second. */
final class MemoryStore implements LedgerStore {
  private record Enrolment(String awardId, long armedW, Map<String, Standing> homes) {}

  private final List<Fact> facts = new ArrayList<>();
  private final Map<String, Enrolment> homes = new HashMap<>();
  final Map<String, Outcome> outcomes = new TreeMap<>();
  final Map<String, Entry> journal = new LinkedHashMap<>();

  private <T extends Fact> Stream<T> all(Class<T> type) {
    return facts.stream().filter(type::isInstance).map(type::cast);
  }

  @Override
  public Set<String> keep(List<Fact> batch) {
    Set<String> events = new LinkedHashSet<>();
    List<Award> awards = new ArrayList<>();
    for (Fact fact : batch) {
      Optional<? extends Fact> newest =
          switch (fact) {
            case Award a -> award(a.awardId());
            case Delivery d ->
                deliveries(d.eventId()).stream()
                    .filter(o -> o.deviceId().equals(d.deviceId()))
                    .findFirst();
            case Manifest m -> manifest(m.eventId());
          };
      if (!newest.equals(Optional.of(fact))) {
        facts.add(fact);
        switch (fact) {
          case Award a -> awards.add(a);
          case Delivery d -> events.add(d.eventId());
          case Manifest m -> events.add(m.eventId());
        }
      }
    }
    for (Award a : awards) {
      all(Manifest.class)
          .filter(m -> m.awardId().equals(a.awardId()))
          .forEach(m -> events.add(m.eventId()));
    }
    return events;
  }

  @Override
  public Optional<Award> award(String awardId) {
    return all(Award.class).filter(a -> a.awardId().equals(awardId)).reduce((_, last) -> last);
  }

  @Override
  public Optional<Manifest> manifest(String eventId) {
    return all(Manifest.class).filter(m -> m.eventId().equals(eventId)).reduce((_, last) -> last);
  }

  @Override
  public List<Delivery> deliveries(String eventId) {
    Map<String, Delivery> newest = new HashMap<>(); // no useful order, on purpose
    all(Delivery.class)
        .filter(d -> d.eventId().equals(eventId))
        .forEach(d -> newest.put(d.deviceId(), d));
    return List.copyOf(newest.values());
  }

  @Override
  public void outcome(String eventId, Outcome outcome) {
    outcomes.put(eventId, outcome);
  }

  @Override
  public Optional<String> enrol(
      String eventId, String awardId, long armedW, SortedMap<String, Standing> present) {
    return Optional.ofNullable(
            homes.put(eventId, new Enrolment(awardId, armedW, Map.copyOf(present))))
        .map(Enrolment::awardId);
  }

  @Override
  public long armedW(String awardId) {
    return homes.values().stream()
        .filter(e -> e.awardId().equals(awardId))
        .mapToLong(Enrolment::armedW)
        .min()
        .orElse(0);
  }

  @Override
  public SortedMap<String, Standing> homes(String awardId) {
    SortedMap<String, Standing> worst = new TreeMap<>();
    for (Enrolment e : homes.values()) {
      if (e.awardId().equals(awardId)) {
        e.homes().forEach((d, s) -> worst.merge(d, s, (a, b) -> a.compareTo(b) >= 0 ? a : b));
      }
    }
    return worst;
  }

  @Override
  public List<Entry.Header> history(Scope scope) {
    return journal.values().stream()
        .filter(e -> e.content().scope().equals(scope) && e.reverses().isEmpty())
        .map(e ->
            new Entry.Header(
                e.entryId(),
                e.content().kind(),
                e.content().digest(),
                journal.containsKey(e.entryId() + ".reversal")))
        .toList();
  }

  @Override
  public Entry entry(String entryId) {
    return Optional.ofNullable(journal.get(entryId)).orElseThrow();
  }

  @Override
  public void append(List<Entry> entries) {
    for (Entry entry : entries) {
      if (journal.putIfAbsent(entry.entryId(), entry) != null) {
        throw new IllegalStateException("booked twice: " + entry.entryId());
      }
    }
  }
}
