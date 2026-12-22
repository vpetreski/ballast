namespace Ballast.Market.Tests;

internal static class Island
{
    private static readonly string Root = FindRoot(AppContext.BaseDirectory);

    public static string Toml => Path.Combine(Root, "scenario/island.toml");
    public static string Trips => Path.Combine(Root, "conformance/vectors/trip.json");

    public static Scenario With(long homes) => Scenario.Read(File.ReadAllText(Toml), homes);

    private static string FindRoot(string from) =>
        File.Exists(Path.Combine(from, "scenario/island.toml")) ? from : FindRoot(Path.GetDirectoryName(from)!);
}
