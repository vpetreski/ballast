using CsCheck;
using Xunit;

namespace Ballast.Market.Tests;

public sealed class AuctionTest
{
    // Few prices, so that ties are common.
    private static readonly Gen<Offer[]> Books = Gen.Select(Gen.Long[1, 50], Gen.Long[0, 12]).Array[0, 12]
        .Select(rows => rows.Select((r, i) => new Offer($"seller-{i}", r.Item1, r.Item2)).ToArray());

    private static readonly Gen<(long Demand, Offer[] Offers)> Auctions = Gen.Select(Gen.Long[0, 200], Books);

    [Fact]
    public void Buys_the_demand_or_everything_there_is_and_never_more() => Auctions.Sample(a =>
        Auction.Clear(a.Demand, a.Offers).Merit.Sum(m => m.AcceptedW) == Math.Min(a.Demand, a.Offers.Sum(o => o.PowerW)));

    [Fact]
    public void Nobody_accepted_asked_for_more_than_the_price_and_nobody_who_asked_for_less_is_refused() => Auctions.Sample(a =>
    {
        var result = Auction.Clear(a.Demand, a.Offers);
        return result.Merit.All(m =>
            m.AcceptedW >= 0 && m.AcceptedW <= m.Offer.PowerW
            && (m.AcceptedW == 0 || m.Offer.PriceMicros <= result.PriceMicros)
            && (m.AcceptedW == m.Offer.PowerW || m.Offer.PriceMicros >= result.PriceMicros));
    });

    [Fact]
    public void The_price_is_what_somebody_accepted_asked_for() => Auctions.Sample(a =>
    {
        var result = Auction.Clear(a.Demand, a.Offers);
        var accepted = result.Merit.Where(m => m.AcceptedW > 0).Select(m => m.Offer.PriceMicros).ToList();
        return result.PriceMicros == (accepted.Count == 0 ? 0 : accepted.Max());
    });

    [Fact]
    public void One_more_offer_at_or_below_the_price_never_raises_it() =>
        Gen.Select(Auctions, Gen.Long[1, 50], Gen.Long[0, 12]).Sample((a, power, price) =>
        {
            var before = Auction.Clear(a.Demand, a.Offers).PriceMicros;
            var after = Auction.Clear(a.Demand, [.. a.Offers, new Offer("one-more", power, Math.Min(price, before))]).PriceMicros;
            return after <= before;
        });

    [Fact]
    public void The_order_of_arrival_decides_nothing() =>
        Auctions.SelectMany(a => Gen.Shuffle(a.Offers).Select(shuffled => (a.Demand, a.Offers, shuffled))).Sample(a =>
        {
            var (one, other) = (Auction.Clear(a.Demand, a.Offers), Auction.Clear(a.Demand, a.shuffled));
            return one.PriceMicros == other.PriceMicros && one.Merit.SequenceEqual(other.Merit);
        });

    [Fact]
    public void At_the_same_price_the_name_decides_and_the_last_offer_is_taken_in_part()
    {
        var result = Auction.Clear(10, [new("b", 6, 5), new("c", 6, 5), new("a", 6, 5)]);
        Assert.Equal([("a", 6L), ("b", 4L), ("c", 0L)], result.Merit.Select(m => (m.Offer.Seller, m.AcceptedW)));
    }

    /// <summary>The demonstration counts on this result. It follows from the committed book; nothing in the code knows period 1.</summary>
    [Theory]
    [InlineData(50)]
    [InlineData(10_000)]
    public void In_period_1_the_committed_book_takes_our_whole_bid_and_clears_at_12(long homes)
    {
        var scenario = Island.With(homes);
        var megawatt = scenario.Scaled(1_000_000);
        var others = Tender.CompetingOffers(new(1), scenario).ToList();
        Assert.Equal(
            [
                ("hydro-1", 7, 5_500_000), ("hydro-2", 5, 11_000_000), ("biogas", 8, 12_000_000), ("gas-1", 18, 12_000_000),
                ("grid-battery", 10, 12_000_000), ("gas-2", 15, 14_500_000), ("diesel", 27, 21_000_000),
            ],
            others.OrderBy(o => o.PriceMicros).ThenBy(o => o.Seller, StringComparer.Ordinal)
                .Select(o => (o.Seller, (int)(o.PowerW / megawatt), (int)o.PriceMicros)));

        for (var brought = 12; brought <= 40; brought++)
        {
            var bid = new Offer(BidPolicy.Seller, brought * megawatt, BidPolicy.AskMicros);
            var result = Auction.Clear(Tender.DemandW(scenario), [.. others, bid]);
            Assert.Equal(12_000_000, result.PriceMicros);
            Assert.Contains(new Accepted(bid, bid.PowerW), result.Merit);
        }
    }

    [Fact]
    public void Prices_do_not_depend_on_how_many_homes_are_simulated()
    {
        for (var period = new Period(1); period.Number <= 500; period = new(period.Number + 1))
        {
            Assert.Equal(PriceWith(50, period), PriceWith(10_000, period));
        }
    }

    private static long PriceWith(long homes, Period period)
    {
        var scenario = Island.With(homes);
        var bid = BidPolicy.Bid(new("f", period, 0, long.MaxValue), scenario)!;
        return Auction.Clear(Tender.DemandW(scenario), [.. Tender.CompetingOffers(period, scenario), bid]).PriceMicros;
    }
}
