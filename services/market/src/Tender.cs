using System.Buffers.Binary;
using System.Security.Cryptography;
using System.Text;

namespace Ballast.Market;

/// <summary>
/// What the operator buys and who else is selling. SYNTHETIC: no real company, plant or price is behind it.
///
/// The operator buys fast reserve for its largest unit, at a fixed price for energy. A competitor's price and power follow from
/// SHA-256("seed|period|name"), so anyone can compute the same book. The seed was chosen among the first numbers so that period 1
/// clears at 12 whether Ballast brings 12 or 40 of the 60 MW: the numbers of the demonstration follow from the book, not from code.
/// </summary>
internal static class Tender
{
    public const string Currency = "ISL";
    public const long UtilisationMicrosPerMwh = 180_000_000;
    private const int Seed = 6;
    private const long PriceStepMicros = 500_000;
    private const long MegawattW = 1_000_000;

    private static readonly Competitor[] Competitors =
    [
        new("hydro-1", 4_000_000, 9, 5, 6),
        new("hydro-2", 7_000_000, 9, 5, 6),
        new("grid-battery", 6_000_000, 13, 6, 7),
        new("biogas", 9_000_000, 9, 4, 5),
        new("gas-1", 10_000_000, 9, 14, 11),
        new("gas-2", 12_000_000, 13, 14, 11),
        new("diesel", 18_000_000, 25, 15, 16),
    ];

    public static long DemandW(Scenario scenario) => scenario.Scaled(scenario.LargestUnitW);

    public static IEnumerable<Offer> CompetingOffers(Period period, Scenario scenario) => Competitors.Select(c =>
    {
        var luck = SHA256.HashData(Encoding.UTF8.GetBytes($"{Seed}|{period.Number}|{c.Name}"));
        var price = c.LeastMicros + (BinaryPrimitives.ReadUInt32BigEndian(luck) % c.Prices * PriceStepMicros);
        var megawatts = c.LeastMw + (BinaryPrimitives.ReadUInt32BigEndian(luck.AsSpan(4)) % c.Sizes);
        return new Offer(c.Name, scenario.Scaled(megawatts * MegawattW), price);
    });

    /// <summary>Asks for one of <c>Prices</c> prices, half a unit apart, and offers one of <c>Sizes</c> sizes, a megawatt apart.</summary>
    private sealed record Competitor(string Name, long LeastMicros, uint Prices, long LeastMw, uint Sizes);
}
