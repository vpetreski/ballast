using System.Text.Json;
using Xunit;

namespace Ballast.Market.Tests;

/// <summary>
/// At which quantile does selling one more megawatt stop paying? The calculation behind the table in README.md.
///
/// Sell the megawatt at quantile q and it is missing with probability q. What a missing one costs is the ledger's Tariff:
/// power that was never armed is not paid for standing ready, homes that are ABSENT give that payment back, homes that are SHORT keep
/// it and pay 150 % of the price of the missing energy (TariffTest there has a test for each). Without an event nobody is paid at all.
/// Keeping the megawatt ready costs what we ask for it, whether it is there or not. Amounts are millionths, per megawatt and period, at
/// the prices of period 1, with the energy that the reference trip takes from one megawatt sold.
/// </summary>
public sealed class SellingTest(ITestOutputHelper output)
{
    private const long Availability = 4 * 12_000_000;
    private const long Cost = 4 * BidPolicy.AskMicros;
    private static readonly long Energy = EnergyPaidPerMegawatt();

    [Fact]
    public void The_table_in_the_readme()
    {
        output.WriteLine($"energy of one event: {Energy}");
        foreach (var milli in (int[])[100, 300, 500, 700, 900])
        {
            output.WriteLine($"P{milli / 10}: absent {IfAbsent(milli, 1),12} short {IfShort(milli, 1),12}");
        }

        Assert.Equal(1_434_238, Energy);
        Assert.Equal((20_490_814, 25_075_678), (IfAbsent(100, 1), IfShort(100, 1)));
        Assert.Equal((717_119, 23_641_441), (IfAbsent(500, 1), IfShort(500, 1)));
        Assert.Equal((-19_056_577, 22_207_203), (IfAbsent(900, 1), IfShort(900, 1)));
    }

    [Fact]
    public void Against_absent_homes_selling_stops_paying_just_above_the_median()
    {
        Assert.Equal(514, LastThatPays(q => IfAbsent(q, 1)));
    }

    [Fact]
    public void The_penalty_for_short_homes_alone_stops_nothing_before_the_twelfth_event_of_a_period()
    {
        Assert.Equal(1000, LastThatPays(q => IfShort(q, 1)));
        Assert.Equal(11, Enumerable.Range(1, 100).Last(events => LastThatPays(q => IfShort(q, events)) == 1000));
    }

    private static long IfAbsent(int milli, int events) => ((1000 - milli) * (Availability + (events * Energy)) / 1000) - Cost;

    private static long IfShort(int milli, int events) =>
        Availability + (((1000 - milli) * events * Energy) - (milli * events * Energy * 3 / 2)) / 1000 - Cost;

    private static int LastThatPays(Func<int, long> value) => Enumerable.Range(0, 1001).Last(q => value(q) >= 0);

    private static long EnergyPaidPerMegawatt()
    {
        using var trips = JsonDocument.Parse(File.ReadAllText(Island.Trips));
        var joules = (long)(trips.RootElement.GetProperty("B").GetProperty("homes_energy_mj").GetDecimal() * 1_000_000);
        var scenario = Island.With(1);
        return joules / (scenario.SoldPerHomeW * scenario.HomesOnIsland / 1_000_000) * Tender.UtilisationMicrosPerMwh / 3_600_000_000;
    }
}
