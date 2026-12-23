package io.vanja.ballast.ledger.domain;

import java.math.BigInteger;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.SortedMap;
import java.util.function.ToLongFunction;

/** Every rule about money, and nothing else. README.md explains it with a worked example. */
final class Tariff {
  /** Assumption: Ballast keeps a tenth of what a home earns. */
  static final long FEE_BASIS_POINTS = 1_000;

  /**
   * Assumption: a joule that was owed and not delivered costs one and a half times what it would
   * have earned.
   */
  static final long SHORTFALL_BASIS_POINTS = 15_000;

  /**
   * Assumption: a disputed home gets at most this much of what was owed set aside. It is what
   * dispatch lets an honest home earn, except for a very small delivery, where dispatch allows half
   * a second of full power.
   */
  static final long HELD_BASIS_POINTS = 10_500;

  private static final BigInteger BASIS = BigInteger.valueOf(10_000);
  private static final BigInteger JOULES_PER_MWH = BigInteger.valueOf(3_600_000_000L);

  private Tariff() {}

  /** For one event: energy delivered, energy missing, and the fee. */
  static List<Draft> event(Award award, Manifest manifest, List<Delivery> deliveries) {
    var book = new Book(new Scope.OfEvent(manifest.eventId()), award, manifest.eventTimeUs());
    List<Delivery> homes =
        deliveries.stream().sorted(Comparator.comparing(Delivery::deviceId)).toList();

    Map<Account, Long> energy =
        weigh(homes, d -> d.verdict() == Verdict.DISPUTED ? heldJ(d) : d.acceptedJ());
    Map<Account, Long> earned =
        book.pay(
            Kind.UTILISATION,
            Shares.floor(JOULES_PER_MWH, sum(energy), award.utilisationMicrosPerMwh()),
            energy);

    Map<Account, Long> missing =
        weigh(
            homes, d -> d.verdict() == Verdict.SHORT ? Math.max(0, d.owedJ() - d.acceptedJ()) : 0);
    book.charge(
        Kind.PENALTY,
        new Account.Operator(),
        Shares.floor(
            JOULES_PER_MWH.multiply(BASIS),
            sum(missing),
            award.utilisationMicrosPerMwh(),
            SHORTFALL_BASIS_POINTS),
        missing);

    book.fee(earned);
    return book.drafts;
  }

  /**
   * A disputed home is weighed by the meter: a device can inflate its own evidence, not its meter.
   */
  private static long heldJ(Delivery d) {
    return Math.min(d.meteredJ(), Shares.floor(BASIS, d.owedJ(), HELD_BASIS_POINTS));
  }

  /**
   * For the whole period: standing ready, as far as it was sold and armed, shared equally by the
   * homes; an absent home gives its share back.
   */
  static List<Draft> award(Award award, long armedW, SortedMap<String, Standing> homes) {
    var book = new Book(new Scope.OfAward(award.awardId()), award, award.periodEndUs());
    Map<Account, Long> equal = new LinkedHashMap<>();
    homes.forEach((device, standing) ->
        equal.put(
            standing == Standing.DISPUTED ? new Account.Held(device) : new Account.Member(device),
            1L));
    long whole = homes.isEmpty() ? 0 : award.availabilityMicros(armedW);
    Map<Account, Long> shares = book.pay(Kind.AVAILABILITY, whole, equal);

    Map<Account, Long> forfeited = new LinkedHashMap<>();
    Map<Account, Long> kept = new LinkedHashMap<>();
    shares.forEach((account, share) -> {
      boolean absent =
          account instanceof Account.Member(String device) && homes.get(device) == Standing.ABSENT;
      (absent ? forfeited : kept).put(account, share);
    });
    book.charge(Kind.PENALTY, new Account.Operator(), sum(forfeited), forfeited);
    book.fee(kept);
    return book.drafts;
  }

  private static Map<Account, Long> weigh(List<Delivery> homes, ToLongFunction<Delivery> weight) {
    Map<Account, Long> weights = new LinkedHashMap<>();
    for (Delivery d : homes) {
      Account account =
          d.verdict() == Verdict.DISPUTED
              ? new Account.Held(d.deviceId())
              : new Account.Member(d.deviceId());
      weights.put(account, weight.applyAsLong(d));
    }
    return weights;
  }

  private static long sum(Map<Account, Long> amounts) {
    return amounts.values().stream().reduce(0L, Math::addExact);
  }

  /**
   * Collects the entries of one scope. Each rounds once, on its whole; the parts then add up to it.
   */
  private static final class Book {
    private final Scope scope;
    private final Award award;
    private final long eventTimeUs;
    private final List<Draft> drafts = new ArrayList<>();

    Book(Scope scope, Award award, long eventTimeUs) {
      this.scope = scope;
      this.award = award;
      this.eventTimeUs = eventTimeUs;
    }

    /** From the operator to the homes. Returns what each got. */
    Map<Account, Long> pay(Kind kind, long whole, Map<Account, Long> weights) {
      return enter(kind, new Account.Operator(), whole, weights, 1);
    }

    /** From the homes to somebody. */
    void charge(Kind kind, Account to, long whole, Map<Account, Long> weights) {
      enter(kind, to, whole, weights, -1);
    }

    /** Held money pays no fee until it is released. */
    void fee(Map<Account, Long> earned) {
      Map<Account, Long> own = new LinkedHashMap<>(earned);
      own.keySet().removeIf(account -> !(account instanceof Account.Member));
      charge(
          Kind.FEE, new Account.Platform(), Shares.floor(BASIS, sum(own), FEE_BASIS_POINTS), own);
    }

    private Map<Account, Long> enter(
        Kind kind, Account counterparty, long whole, Map<Account, Long> weights, int sign) {
      long[] parts =
          Shares.split(whole, weights.values().stream().mapToLong(Long::longValue).toArray());
      Map<Account, Long> amounts = new LinkedHashMap<>();
      List<Posting> postings = new ArrayList<>();
      int i = 0;
      for (Account account : weights.keySet()) {
        long part = parts[i++];
        amounts.put(account, part);
        if (part != 0) {
          postings.add(new Posting(account.id(), sign * part));
        }
      }
      if (whole != 0) {
        postings.add(new Posting(counterparty.id(), -sign * whole));
        drafts.add(
            new Draft(scope, kind, award.awardId(), eventTimeUs, award.currency(), postings));
      }
      return amounts;
    }
  }
}
