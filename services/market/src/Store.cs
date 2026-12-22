using System.Reflection;
using Ballast.Contracts.Common.V1;
using Ballast.Contracts.Market.V1;
using Dapper;
using Google.Protobuf;
using Google.Protobuf.WellKnownTypes;
using Npgsql;

namespace Ballast.Market;

/// <summary>Where a message was in Kafka, and what it was.</summary>
internal sealed record Origin(int Partition, long Offset, byte[]? Value, string? Traceparent);

/// <summary>What came of an auction. <c>SoldW</c> is zero when we did not bid or were too expensive.</summary>
internal sealed record Held(Period Period, long BidW, long SoldW, long PriceMicros);

internal sealed record Unsent(int Period, byte[] Message, string? Traceparent);

/// <summary>
/// Everything the market remembers. Each change is one transaction that first takes the same lock, so two instances take turns:
/// a forecast is either in time, and the auction sees it, or late.
/// </summary>
internal sealed class Store(NpgsqlDataSource database, Scenario scenario, TimeProvider wall)
{
    static Store() => DefaultTypeMap.MatchNamesWithUnderscores = true;

    public Task MigrateAsync() => InTurnAsync(async db =>
    {
        await db.ExecuteAsync("create table if not exists migrations (name text primary key)");
        var done = (await db.QueryAsync<string>("select name from migrations")).ToHashSet();
        var assembly = Assembly.GetExecutingAssembly();
        foreach (var name in assembly.GetManifestResourceNames().Where(n => !done.Contains(n)).Order(StringComparer.Ordinal))
        {
            using var sql = new StreamReader(assembly.GetManifestResourceStream(name)!);
            await db.ExecuteAsync(await sql.ReadToEndAsync());
            await db.ExecuteAsync("insert into migrations values (@name)", new { name });
        }

        return done.Count;
    });

    /// <summary>False if the forecast came after its gate. One that we already have changes nothing.</summary>
    public Task<bool> KeepAsync(Forecast forecast, Origin origin) => InTurnAsync(async db =>
    {
        var row = new { forecast.MessageId, Period = forecast.Period.Number, forecast.MadeAtUs, forecast.P10W, origin.Traceparent };
        if (await db.ExecuteScalarAsync<bool>("select exists (select from forecasts where message_id = @MessageId)", row))
        {
            return true;
        }

        var held = await db.ExecuteScalarAsync<bool>("select exists (select from auctions where period = @Period)", row);
        if (held || !Gate.InTime(forecast.Period, forecast.MadeAtUs))
        {
            await SetAsideAsync(db, origin, "late", forecast.Period.Number);
            return false;
        }

        await db.ExecuteAsync("insert into forecasts values (@MessageId, @Period, @MadeAtUs, @P10W, @Traceparent)", row);
        return true;
    });

    public Task SetAsideAsync(Origin origin, string reason) => InTurnAsync(db => SetAsideAsync(db, origin, reason, null));

    public async Task<bool> HasForecastAsync(Period period)
    {
        await using var db = await database.OpenConnectionAsync();
        return await db.ExecuteScalarAsync<bool>("select exists (select from forecasts where period = @Number)", period);
    }

    public async Task<bool> IsHeldAsync(Period period)
    {
        await using var db = await database.OpenConnectionAsync();
        return await db.ExecuteScalarAsync<bool>("select exists (select from auctions where period = @Number)", period);
    }

    /// <summary>
    /// Holds the auction of a period with the newest forecast that came in time. The order book, the result and the award are written
    /// together or not at all. Null if it was held before: what was sold stays sold.
    /// </summary>
    public Task<Held?> HoldAsync(Period period, long nowUs) => InTurnAsync(async db =>
    {
        if (await db.ExecuteScalarAsync<bool>("select exists (select from auctions where period = @Number)", period))
        {
            return null;
        }

        var newest = await db.QueryFirstOrDefaultAsync<(string MessageId, long MadeAtUs, long P10W, string? Traceparent)?>(
            "select message_id, made_at_us, p10_w, traceparent from forecasts where period = @Number "
            + "order by made_at_us desc, message_id desc limit 1",
            period);
        using var step = Telemetry.Step("hold auction", newest?.Traceparent);

        var forecast = newest is { } n ? new Forecast(n.MessageId, period, n.MadeAtUs, n.P10W) : null;
        var bid = BidPolicy.Bid(forecast, scenario);
        var offers = Tender.CompetingOffers(period, scenario);
        var demandW = Tender.DemandW(scenario);
        var clearing = Auction.Clear(demandW, bid is null ? offers : offers.Append(bid));

        await db.ExecuteAsync(
            "insert into auctions values (@Number, @nowUs, @MessageId, @demandW, @PriceMicros)",
            new { period.Number, nowUs, forecast?.MessageId, demandW, clearing.PriceMicros });
        await db.ExecuteAsync(
            "insert into offers values (@Number, @Seller, @PowerW, @PriceMicros, @AcceptedW)",
            clearing.Merit.Select(m => new { period.Number, m.Offer.Seller, m.Offer.PowerW, m.Offer.PriceMicros, m.AcceptedW }));

        var soldW = clearing.Merit.Where(m => m.Offer == bid).Sum(m => m.AcceptedW);
        if (soldW > 0)
        {
            var message = AwardFor(period, soldW, clearing.PriceMicros, nowUs).ToByteArray();
            await db.ExecuteAsync(
                "insert into awards values (@Number, @message, @Id)",
                new { period.Number, message, step?.Id });
        }

        return new Held(period, bid?.PowerW ?? 0, soldW, clearing.PriceMicros);
    });

    public async Task<IReadOnlyList<Unsent>> UnsentAsync()
    {
        await using var db = await database.OpenConnectionAsync();
        return [.. await db.QueryAsync<Unsent>("select period, message, traceparent from awards where not sent order by period")];
    }

    public Task SentAsync(int period) =>
        InTurnAsync(db => db.ExecuteAsync("update awards set sent = true where period = @period", new { period }));

    private Award AwardFor(Period period, long soldW, long priceMicros, long nowUs) => new()
    {
        Meta = new Meta
        {
            MessageId = period.AwardId,
            EventTimeUs = nowUs,
            ProducedAt = Timestamp.FromDateTimeOffset(wall.GetUtcNow()),
            Producer = "market",
        },
        AwardId = period.AwardId,
        PeriodStartUs = period.StartUs,
        PeriodEndUs = period.EndUs,
        AwardedW = soldW,
        AvailabilityPriceMicrosPerMwH = priceMicros,
        UtilisationPriceMicrosPerMwh = Tender.UtilisationMicrosPerMwh,
        Currency = Tender.Currency,
    };

    private static Task<int> SetAsideAsync(NpgsqlConnection db, Origin origin, string reason, int? period) => db.ExecuteAsync(
        "insert into set_aside values (@Partition, @Offset, @reason, @period, @Value) on conflict do nothing",
        new { origin.Partition, origin.Offset, reason, period, origin.Value });

    private async Task<T> InTurnAsync<T>(Func<NpgsqlConnection, Task<T>> work)
    {
        await using var db = await database.OpenConnectionAsync();
        await using var transaction = await db.BeginTransactionAsync();
        await db.ExecuteAsync("select pg_advisory_xact_lock(7470)");
        var result = await work(db);
        await transaction.CommitAsync();
        return result;
    }
}
