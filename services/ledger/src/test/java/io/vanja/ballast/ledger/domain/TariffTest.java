package io.vanja.ballast.ledger.domain;

import static org.junit.jupiter.api.Assertions.assertEquals;

import java.util.List;
import java.util.Map;
import java.util.TreeMap;
import java.util.stream.Collectors;
import org.junit.jupiter.api.Test;

/** The worked example of README.md, number by number. */
class TariffTest {
  // 16 kW for four hours at 12 a megawatt and hour, 180 a megawatt hour.
  private final Award award =
      new Award("a", "award-1", 0, 14_400_000_000L, 16_000, 12_000_000, 180_000_000, "ISL");

  private final List<Delivery> deliveries =
      List.of(
          delivery("home-1", 100_000, 100_000, 100_000, Verdict.DELIVERED),
          delivery("home-2", 100_000, 40_000, 40_000, Verdict.SHORT),
          delivery("home-3", 100_000, 0, 0, Verdict.ABSENT),
          delivery("home-4", 100_000, 70_000, 0, Verdict.DISPUTED));

  @Test
  void theEvent() {
    Map<Kind, Map<String, Long>> entries =
        book(Tariff.event(award, Story.manifest("m", "event", "award-1", deliveries), deliveries));
    assertEquals(
        Map.of(
            "operator",
            -10_500L,
            "member:home-1",
            5_000L,
            "member:home-2",
            2_000L,
            "held:home-4",
            3_500L),
        entries.get(Kind.UTILISATION));
    assertEquals(Map.of("operator", 4_500L, "member:home-2", -4_500L), entries.get(Kind.PENALTY));
    assertEquals(
        Map.of("platform", 700L, "member:home-1", -500L, "member:home-2", -200L),
        entries.get(Kind.FEE));
  }

  @Test
  void thePeriod() {
    var homes = new TreeMap<String, Standing>();
    deliveries.forEach(d -> homes.put(d.deviceId(), Standing.of(d.verdict())));
    Map<Kind, Map<String, Long>> entries = book(Tariff.award(award, homes));
    assertEquals(
        Map.of(
            "operator",
            -768_000L,
            "member:home-1",
            192_000L,
            "member:home-2",
            192_000L,
            "member:home-3",
            192_000L,
            "held:home-4",
            192_000L),
        entries.get(Kind.AVAILABILITY));
    assertEquals(
        Map.of("operator", 192_000L, "member:home-3", -192_000L), entries.get(Kind.PENALTY));
    assertEquals(
        Map.of("platform", 38_400L, "member:home-1", -19_200L, "member:home-2", -19_200L),
        entries.get(Kind.FEE));
  }

  private static Delivery delivery(
      String home, long owed, long metered, long accepted, Verdict verdict) {
    return new Delivery("d-" + home, "event", "award-1", home, owed, metered, accepted, verdict);
  }

  private static Map<Kind, Map<String, Long>> book(List<Draft> drafts) {
    return drafts.stream()
        .collect(
            Collectors.toMap(
                Draft::kind,
                d ->
                    d.postings().stream()
                        .collect(Collectors.toMap(Posting::accountId, Posting::amountMicros))));
  }
}
