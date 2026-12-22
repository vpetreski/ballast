namespace Ballast.Market;

/// <summary>Four hours of scenario time. Period 1 starts with the scenario; award-1 is what was sold for it.</summary>
internal readonly record struct Period(int Number)
{
    public const long HourUs = 3_600_000_000;
    public const long LengthUs = 4 * HourUs;

    public long StartUs => (Number - 1) * LengthUs;
    public long EndUs => StartUs + LengthUs;
    public string AwardId => $"award-{Number}";

    /// <summary>Null unless these are exactly the limits of a period.</summary>
    public static Period? Between(long startUs, long endUs) =>
        startUs >= 0 && startUs % LengthUs == 0 && startUs / LengthUs < int.MaxValue && endUs - startUs == LengthUs
            ? At(startUs)
            : null;

    public static Period At(long scenarioUs) => new(checked((int)(scenarioUs / LengthUs) + 1));
}

/// <summary>
/// When an auction closes, and which forecasts it may use. This is the whole rule.
///
/// The gate of a period closes half an hour before the period starts. The newest forecast made by then counts; a later one does
/// not, however late the auction is computed. Once a period has started, nobody can sell it any more. The forecast service publishes
/// one hour before the start and revises after that: a gate at one hour would find every first forecast late.
///
/// Period 1 starts with the scenario, so there is no time before it. Its gate closes as soon as there is a forecast to bid with,
/// plus two seconds by the wall clock for a better one, because the first forecast may have seen only part of the fleet.
/// Until then it can be sold as long as it lasts: the whole island is waiting for this award.
/// </summary>
internal static class Gate
{
    public const long LeadUs = Period.HourUs / 2;
    public static readonly TimeSpan Grace = TimeSpan.FromSeconds(2);

    public static bool ClosesAtStartUp(Period period) => period.Number == 1;

    public static bool InTime(Period period, long madeAtUs) => ClosesAtStartUp(period) || madeAtUs <= period.StartUs - LeadUs;

    /// <summary>The periods whose auction may be held at this moment. A clock that jumps ahead skips the ones it jumped over.</summary>
    public static IEnumerable<Period> Open(long nowUs)
    {
        if (nowUs < 0)
        {
            yield break;
        }

        var current = Period.At(nowUs);
        if (ClosesAtStartUp(current))
        {
            yield return current;
        }

        var next = new Period(current.Number + 1);
        if (nowUs >= next.StartUs - LeadUs)
        {
            yield return next;
        }
    }
}
