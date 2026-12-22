using Ballast.Contracts.Market.V1;
using Google.Protobuf;

namespace Ballast.Market;

/// <summary>What the fleet can give in a period with nine chances out of ten, as somebody saw it at a moment in scenario time.</summary>
internal sealed record Forecast(string MessageId, Period Period, long MadeAtUs, long P10W);

/// <summary>A district's forecast is for display: districts do not add up to the fleet.</summary>
internal sealed record NotForUs;

internal sealed record Unusable(string Reason);

/// <summary>What a message on forecast.availability.v1 turns out to be. Whoever reads one must handle all three.</summary>
internal union Message(Forecast, NotForUs, Unusable)
{
    private const int P10 = 100;
    private const int LongestId = 200;

    public static Message Read(byte[]? value)
    {
        AvailabilityForecast forecast;
        try
        {
            forecast = AvailabilityForecast.Parser.ParseFrom(value ?? []);
        }
        catch (InvalidProtocolBufferException)
        {
            return new Unusable("not an AvailabilityForecast");
        }

        if (forecast.Scope is not "fleet")
        {
            return forecast.Scope is "" ? new Unusable("no scope") : new NotForUs();
        }

        // PostgreSQL refuses a NUL in text. Such an id would fail again and again and block every message behind it.
        var id = forecast.Meta?.MessageId ?? "";
        if (id.Length is 0 or > LongestId || id.Any(char.IsControl))
        {
            return new Unusable("no usable message id");
        }

        if (Period.Between(forecast.PeriodStartUs, forecast.PeriodEndUs) is not { } period)
        {
            return new Unusable("not a period of this market");
        }

        var p10 = forecast.Quantiles.Where(q => q.ProbabilityMilli == P10).ToList();
        return p10 is [{ PowerW: >= 0 }]
            ? new Forecast(id, period, forecast.Meta!.EventTimeUs, p10[0].PowerW)
            : new Unusable("needs exactly one P10, not negative");
    }
}
