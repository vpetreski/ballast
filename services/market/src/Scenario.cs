using Tomlyn;
using Tomlyn.Model;

namespace Ballast.Market;

/// <summary>What the market needs from scenario/island.toml, in watts and scaled to the number of homes that are simulated.</summary>
internal sealed record Scenario(long HomesOnIsland, long HomesSimulated, long SoldPerHomeW, long LargestUnitW)
{
    /// <summary>50 homes sell in a market that is 200 times smaller than the island's, so prices do not depend on their number.</summary>
    public long Scaled(long islandW) => islandW * HomesSimulated / HomesOnIsland;

    public static Scenario Read(string toml, long homesSimulated)
    {
        var model = TomlSerializer.Deserialize<TomlTable>(toml) ?? throw new FormatException("the scenario is empty");
        var homes = (TomlTable)model["homes"];
        var count = (long)homes["count"];
        return new(count, homesSimulated, Watts(homes["awarded_mw"]) / count, Watts(((TomlTable)model["trip"])["lost_mw"]));
    }

    private static long Watts(object megawatts) =>
        (long)(Convert.ToDecimal(megawatts, System.Globalization.CultureInfo.InvariantCulture) * 1_000_000);
}
