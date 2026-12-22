using Ballast.Contracts.Market.V1;
using CsCheck;
using Npgsql;
using Xunit;

namespace Ballast.Market.Tests;

/// <summary>The rules that the database keeps, against a real one. Every check uses a period of its own.</summary>
public sealed class StoreTest(Surroundings around) : IClassFixture<Surroundings>, IAsyncLifetime
{
    private static int _lastPeriod = 1;
    private static int _lastOffset;

    private readonly NpgsqlDataSource _database = NpgsqlDataSource.Create(around.Database);
    private Store Store => new(_database, Island.With(10_000), TimeProvider.System);

    public async ValueTask InitializeAsync() => await Store.MigrateAsync();

    public ValueTask DisposeAsync() => _database.DisposeAsync();

    [Fact]
    public async Task Whatever_order_and_however_often_forecasts_arrive_the_newest_in_time_is_bid_with() =>
        await Gen.Select(Gen.Int[-3, 3], Gen.Long[1, 39]).Array[1, 6]
            .SelectMany(made => Gen.Int[0, made.Length - 1].Array[0, 12].Select(again => (made, again)))
            .SampleAsync(async story =>
            {
                var period = NextPeriod();
                var gateUs = period.StartUs - Gate.LeadUs;
                var made = story.made.Select((m, i) =>
                    new Forecast($"{period.Number}-{i}", period, gateUs + m.Item1, m.Item2 * 1_000_000)).ToArray();
                var again = story.again.Select(i => made[i]);
                foreach (var forecast in made.Concat(again).Concat(made.Reverse()))
                {
                    await KeepAsync(forecast);
                }

                var wanted = made.Where(f => f.MadeAtUs <= gateUs).OrderBy(f => f.MadeAtUs)
                    .ThenBy(f => f.MessageId, StringComparer.Ordinal).LastOrDefault();
                var held = await Store.HoldAsync(period, gateUs);
                return held?.BidW == (wanted?.P10W ?? 0);
            }, iter: 100, threads: 4);

    [Fact]
    public async Task Many_at_once_hold_an_auction_once()
    {
        var period = NextPeriod();
        await KeepAsync(new($"{period.Number}", period, 0, 30_000_000));
        var results = await Task.WhenAll(Enumerable.Range(0, 20).Select(i => Task.Run(() => Store.HoldAsync(period, i))));
        Assert.Single(results, r => r is not null);
        Assert.Single(await Store.UnsentAsync(), a => a.Period == period.Number);
    }

    [Fact]
    public async Task After_the_auction_a_forecast_is_late_even_if_it_was_made_in_time()
    {
        var period = NextPeriod();
        Assert.True(await KeepAsync(new("early", period, 0, 30_000_000)));
        await Store.HoldAsync(period, 0);
        Assert.True(await KeepAsync(new("early", period, 0, 30_000_000))); // the same message again is not a late one
        Assert.False(await KeepAsync(new("in the post", period, 1, 1)));
        Assert.Null(await Store.HoldAsync(period, 1));
    }

    [Fact]
    public async Task Killed_between_deciding_and_sending_the_same_bytes_are_still_there()
    {
        var period = NextPeriod();
        await KeepAsync(new($"{period.Number}", period, 0, 30_000_000));
        var held = await Store.HoldAsync(period, 5);
        var first = Assert.Single(await Store.UnsentAsync(), a => a.Period == period.Number);
        var second = Assert.Single(await Store.UnsentAsync(), a => a.Period == period.Number);
        Assert.Equal(first.Message, second.Message);

        var award = Award.Parser.ParseFrom(first.Message);
        Assert.Equal((period.AwardId, period.AwardId, 5), (award.AwardId, award.Meta.MessageId, award.Meta.EventTimeUs));
        Assert.Equal((held!.SoldW, held.PriceMicros), (award.AwardedW, award.AvailabilityPriceMicrosPerMwH));

        await Store.SentAsync(period.Number);
        Assert.DoesNotContain(await Store.UnsentAsync(), a => a.Period == period.Number);
    }

    [Fact]
    public async Task Without_a_forecast_the_auction_is_held_without_us()
    {
        var period = NextPeriod();
        var held = await Store.HoldAsync(period, 0);
        Assert.Equal((0, 0), (held!.BidW, held.SoldW));
        Assert.DoesNotContain(await Store.UnsentAsync(), a => a.Period == period.Number);
    }

    private static Period NextPeriod() => new(Interlocked.Increment(ref _lastPeriod));

    private Task<bool> KeepAsync(Forecast forecast) =>
        Store.KeepAsync(forecast, new(0, Interlocked.Increment(ref _lastOffset), [], null));
}
