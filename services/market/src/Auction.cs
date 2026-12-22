namespace Ballast.Market;

/// <summary>Power a seller would keep ready, and the least it wants for that per megawatt and hour.</summary>
internal sealed record Offer(string Seller, long PowerW, long PriceMicros);

internal sealed record Accepted(Offer Offer, long AcceptedW);

/// <summary>Every offer in the order it was considered, and the one price that everyone accepted is paid.</summary>
internal sealed record Clearing(long PriceMicros, IReadOnlyList<Accepted> Merit);

/// <summary>
/// Pay-as-cleared: buy from the cheapest until the demand is met. The last offer needed may be taken in part, and its price is
/// what everyone gets. Equal prices go by the seller's name, so that the order in which offers arrive decides nothing.
/// </summary>
internal static class Auction
{
    public static Clearing Clear(long demandW, IEnumerable<Offer> offers)
    {
        var (open, price) = (demandW, 0L);
        var merit = new List<Accepted>();
        foreach (var offer in offers.OrderBy(o => o.PriceMicros).ThenBy(o => o.Seller, StringComparer.Ordinal))
        {
            var taken = Math.Min(offer.PowerW, open);
            open -= taken;
            price = taken > 0 ? offer.PriceMicros : price;
            merit.Add(new(offer, taken));
        }

        return new(price, merit);
    }
}
