namespace Ballast.Market;

/// <summary>
/// We sell what the fleet can give nine times out of ten, and never more than the scenario says each home sells.
/// README.md has the reasoning and SellingTest the calculation.
/// </summary>
internal static class BidPolicy
{
    public const string Seller = "ballast";

    /// <summary>Assumption: keeping a megawatt ready for an hour costs the homes 6. In a pay-as-cleared auction one asks for one's cost.</summary>
    public const long AskMicros = 6_000_000;

    public static Offer? Bid(Forecast? forecast, Scenario scenario)
    {
        var powerW = Math.Min(forecast?.P10W ?? 0, scenario.SoldPerHomeW * scenario.HomesSimulated);
        return powerW > 0 ? new(Seller, powerW, AskMicros) : null;
    }
}
