using Ballast.Contracts.Common.V1;
using Ballast.Contracts.Market.V1;
using Ballast.Contracts.Sim.V1;
using CsCheck;
using Google.Protobuf;
using Google.Protobuf.WellKnownTypes;
using Xunit;

namespace Ballast.Market.Tests;

/// <summary>The gate, the clock, the bid and the messages: everything small that must be exact.</summary>
public sealed class RulesTest
{
    private const long Hour = Period.HourUs;

    [Fact]
    public void The_gate_closes_half_an_hour_before_the_period_and_the_first_one_at_start_up()
    {
        Assert.Equal([1], OpenAt(0));
        Assert.Equal([1], OpenAt((7 * Hour / 2) - 1));
        Assert.Equal([1, 2], OpenAt(7 * Hour / 2));
        Assert.Equal([], OpenAt(4 * Hour));
        Assert.Equal([3], OpenAt(15 * Hour / 2));
        Assert.Equal([], OpenAt(8 * Hour));
        Assert.Equal([], OpenAt(-1));
        Assert.True(Gate.InTime(new(2), 7 * Hour / 2));
        Assert.False(Gate.InTime(new(2), (7 * Hour / 2) + 1));
        Assert.True(Gate.InTime(new(1), 2 * Hour));

        static IEnumerable<int> OpenAt(long nowUs) => Gate.Open(nowUs).Select(p => p.Number);
    }

    [Fact]
    public void A_period_is_sold_only_between_its_gate_and_its_start() => Gen.Long[0, 1_000_000 * Hour].Sample(nowUs =>
        Gate.Open(nowUs).All(p => p.Number == 1 ? nowUs < p.EndUs : p.StartUs - (Hour / 2) <= nowUs && nowUs < p.StartUs));

    [Fact]
    public void The_clock_follows_the_newest_anchor()
    {
        var start = new DateTimeOffset(2026, 1, 1, 0, 0, 0, TimeSpan.Zero);
        var clock = new ScenarioClock(new Stopped(start.AddSeconds(2)));
        Assert.Null(clock.NowUs);
        clock.Follow(Anchor(revision: 2, scenarioUs: 1_000_000, speedMilli: 10_000));
        clock.Follow(Anchor(revision: 1, scenarioUs: 0, speedMilli: 1000));
        Assert.Equal(21_000_000, clock.NowUs);

        ClockAnchor Anchor(long revision, long scenarioUs, long speedMilli) => new()
        {
            AnchorWall = Timestamp.FromDateTimeOffset(start),
            AnchorScenarioUs = scenarioUs,
            SpeedMilli = speedMilli,
            Revision = revision,
        };
    }

    [Theory]
    [InlineData(500, 150_000, 150_000)] // the fleet can do less than the share: sell what it can
    [InlineData(500, 9_000_000, 2_000_000)] // more: never above the share, 4 kW a home
    [InlineData(500, 0, 0)]
    public void We_sell_the_p10_and_never_more_than_the_share(long homes, long p10W, long wantedW) =>
        Assert.Equal(wantedW, BidPolicy.Bid(new("f", new(1), 0, p10W), Island.With(homes))?.PowerW ?? 0);

    [Fact]
    public void No_forecast_no_bid() => Assert.Null(BidPolicy.Bid(null, Island.With(50)));

    [Fact]
    public void A_forecast_for_the_fleet_is_read()
    {
        Assert.Equal(new Forecast("f-1", new(2), 77, 1234), Message.Read(Good().ToByteArray()).Value);
        Assert.IsType<NotForUs>(Message.Read(With(f => f.Scope = "district-01")).Value);
    }

    [Fact]
    public void What_can_never_be_used_has_a_reason()
    {
        byte[]?[] useless =
        [
            null, [], [0xff, 0x01],
            With(f => f.Meta = null), With(f => f.Meta.MessageId = ""), With(f => f.Meta.MessageId = "nul\0"),
            With(f => f.PeriodStartUs++), With(f => f.PeriodEndUs++), With(f => f.PeriodStartUs = f.PeriodEndUs),
            With(f => (f.PeriodStartUs, f.PeriodEndUs) = (-4 * Hour, 0)),
            With(f => f.Quantiles.Clear()), With(f => f.Quantiles.Add(f.Quantiles[0])), With(f => f.Quantiles[0].PowerW = -1),
        ];
        Assert.All(useless, value => Assert.IsType<Unusable>(Message.Read(value).Value));
    }

    [Fact]
    public void Random_bytes_never_break_the_reader() =>
        Gen.Byte.Array[0, 60].Sample(bytes => Message.Read(bytes).Value is not null);

    private static AvailabilityForecast Good() => new()
    {
        Meta = new Meta { MessageId = "f-1", EventTimeUs = 77 },
        Scope = "fleet",
        PeriodStartUs = 4 * Hour,
        PeriodEndUs = 8 * Hour,
        Quantiles = { new PowerQuantile { ProbabilityMilli = 100, PowerW = 1234 }, new PowerQuantile { ProbabilityMilli = 500, PowerW = 5678 } },
    };

    private static byte[] With(Action<AvailabilityForecast> change)
    {
        var forecast = Good();
        change(forecast);
        return forecast.ToByteArray();
    }

    private sealed class Stopped(DateTimeOffset now) : TimeProvider
    {
        public override DateTimeOffset GetUtcNow() => now;
    }
}
