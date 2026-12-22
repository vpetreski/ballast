using System.Text.Json.Serialization;
using Dapper;
using Npgsql;

namespace Ballast.Market;

/// <summary>Read-only: it shows what is committed, whichever instance decided it.</summary>
internal static class Http
{
    public static void MapMarket(this WebApplication app)
    {
        app.MapGet("/healthz", (Trader trader) => trader.Healthy
            ? Results.Ok(new Health("ok", "market"))
            : Results.Json(new Health("unavailable", "market"), MarketJson.Default.Health, statusCode: 503));

        app.MapGet("/v1/awards", async (NpgsqlDataSource database) =>
        {
            await using var db = await database.OpenConnectionAsync();
            var rows = await db.QueryAsync<(int Period, long AwardedW, long PriceMicros, bool Sent)>(
                "select period, accepted_w, a.price_micros, sent from awards join auctions a using (period) join offers o using (period) "
                + "where seller = @Seller order by period",
                new { BidPolicy.Seller });
            return rows.Select(r => AwardView.Of(new(r.Period), r.AwardedW, r.PriceMicros, r.Sent)).ToArray();
        });

        app.MapGet("/v1/auctions/{period:int}", async (int period, NpgsqlDataSource database) =>
        {
            await using var db = await database.OpenConnectionAsync();
            var auction = await db.QueryFirstOrDefaultAsync<(long HeldAtUs, long DemandW, long PriceMicros)?>(
                "select held_at_us, demand_w, price_micros from auctions where period = @period", new { period });
            if (auction is not { } held)
            {
                return Results.NotFound(new Problem("no auction has been held for this period"));
            }

            var forecast = await db.QueryFirstOrDefaultAsync<ForecastView>(
                "select message_id, made_at_us, p10_w from forecasts join auctions a on message_id = forecast_message_id where a.period = @period",
                new { period });
            var late = await db.ExecuteScalarAsync<long>("select count(*) from set_aside where period = @period", new { period });
            var offers = await db.QueryAsync<OfferView>(
                "select seller, price_micros, power_w, accepted_w from offers where period = @period order by price_micros, seller collate \"C\"",
                new { period });
            var p = new Period(period);
            return Results.Ok(new AuctionView(
                period, p.StartUs, p.EndUs, held.HeldAtUs, forecast, late, held.DemandW, held.PriceMicros, Tender.Currency, [.. offers]));
        });
    }
}

internal sealed record Health(string Status, string Service);

internal sealed record Problem(string Error);

internal sealed record AwardView(
    string AwardId, int Period, long PeriodStartUs, long PeriodEndUs, long AwardedW,
    long AvailabilityPriceMicrosPerMwH, long UtilisationPriceMicrosPerMwh, string Currency, bool Sent)
{
    public static AwardView Of(Period period, long awardedW, long priceMicros, bool sent) => new(
        period.AwardId, period.Number, period.StartUs, period.EndUs, awardedW,
        priceMicros, Tender.UtilisationMicrosPerMwh, Tender.Currency, sent);
}

internal sealed record ForecastView(string MessageId, long MadeAtUs, long P10W);

internal sealed record OfferView(string Seller, long PriceMicros, long PowerW, long AcceptedW);

/// <summary>Everything needed to check a result by hand: add up <c>AcceptedW</c> from the top until the demand is met.</summary>
internal sealed record AuctionView(
    int Period, long PeriodStartUs, long PeriodEndUs, long HeldAtUs, ForecastView? Forecast, long LateForecasts,
    long DemandW, long ClearingPriceMicros, string Currency, OfferView[] SyntheticOrderBook);

/// <summary>Written by the compiler, so that nothing is looked up by reflection at run time.</summary>
[JsonSourceGenerationOptions(PropertyNamingPolicy = JsonKnownNamingPolicy.SnakeCaseLower)]
[JsonSerializable(typeof(Health))]
[JsonSerializable(typeof(Problem))]
[JsonSerializable(typeof(AwardView[]))]
[JsonSerializable(typeof(AuctionView))]
internal sealed partial class MarketJson : JsonSerializerContext;
