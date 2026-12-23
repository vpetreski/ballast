# market

Before each four-hour period, market offers the operator the power the homes can almost surely give, and holds the auction that
decides how much of it is bought and at what price. The result is one award per period, and it never changes.

**The other sellers are synthetic.** Names, prices and sizes come from a seeded generator; no real company or market is behind them.

## Why C#

An auction is a short calculation that must be exact, and a service around it that must not lose the answer. Records with value equality
and LINQ keep the calculation to one small function. C# 15's unions say that a message is a forecast, not for us or unusable, and the
compiler refuses a `switch` that forgets one of them. Arithmetic is `checked`, so an overflow is an error and not a price. The compiler also writes
the JSON, logging and routing code that would otherwise be looked up by reflection at run time.

It runs on the ordinary JIT runtime. Native AOT would be smaller, but the Kafka client does not claim to support it, so neither do we.

## How it works

```mermaid
flowchart LR
  C[sim.clock.v1] --> T
  F[forecast.availability.v1] --> T[Trader<br/>one step after another]
  T -->|gate closed and<br/>every forecast read| H[hold the auction]
  H -->|one transaction| P[(forecasts, order book,<br/>result, unsent award)]
  P --> S[send, then mark as sent] --> A[market.awards.v1]
  P --> W[GET /v1/awards<br/>GET /v1/auctions/period]
```

| File | What it holds |
|---|---|
| `Auction.cs` | the clearing: pure |
| `Period.cs` | the four-hour periods, and the whole rule about when a gate closes |
| `BidPolicy.cs` | how much we sell, and what we ask for it |
| `Tender.cs` | what the operator buys, and the synthetic competitors |
| `Forecast.cs` | what a message turns out to be: used, not for us, or useless with a reason |
| `Store.cs` | every transaction |
| `Trader.cs`, `Kafka.cs` | the loop and its two ends |

**The gate.** It closes half an hour of scenario time before the period starts; the forecast service publishes one hour before and revises after that. The
newest forecast *made* by then counts. One made later, or one
that arrives after the auction, goes to `set_aside` with the reason `late` and is counted. A period that has started is not sold any more.
Period 1 starts with the scenario and has no time before it, so its gate closes at start-up: two seconds by the wall clock after the first
forecast for it. The rule is written once, in `Gate` in [`Period.cs`](src/Period.cs).

**The auction.** The operator buys reserve for its largest unit, 60 MW. It takes the cheapest offers until that is met; the last one may be taken in part. The
price of the last one is paid to all. At equal prices the seller's name decides, because the order in which offers arrive must not. With
50 homes instead of 10,000 the whole market is 200 times smaller, so the price does not depend on how many homes are simulated.

**The first period** clears at 12 per MW and hour with our whole bid accepted, and the end-to-end test computes its payment from that. No code
knows this. The seed of the generator was chosen so that the first order book has this result, whether we bring 12 or 40 MW; `AuctionTest` has the
book. Every later period comes from the same generator. The price for energy, 180 per MWh, is fixed by the operator and not part of the auction.

    curl -s localhost:7470/v1/auctions/1

shows the demand, the forecast that was used, how many came too late, and every offer in the order it was considered. Add up `accepted_w` from
the top until the demand is met: the last price is the clearing price.

## How much to sell

We sell the P10: the power that is there nine times out of ten. Never more than the scenario's 4 kW per home, whatever the forecast says.

Is that the most profitable quantile? No. Sell one more megawatt at quantile *q*, and it is missing with probability *q*. The ledger's rule
(`services/ledger`, `Tariff`) says what a missing megawatt costs. If the homes for it could not be armed, the operator does not pay for keeping it ready:
the ledger pays for what was sold or what was armed, whichever is less. If they were armed and then absent, they give that payment back. If they
fall short, they keep it and pay 150 % of the price of the missing energy. With the price of period 1, one event like the reference trip in the period,
and our assumption that keeping a megawatt ready costs 6 per hour, one megawatt for four hours is worth on average:

| Sold at | if missing homes are absent or were never armed | if they fall short |
|---|---:|---:|
| P10 | 20.49 | 25.08 |
| P30 | 10.60 | 24.36 |
| P50 | 0.72 | 23.64 |
| P70 | −9.17 | 22.92 |
| P90 | −19.06 | 22.21 |

    dotnet test --project tests --filter-class '*SellingTest' --output Detailed

- **Against absent homes, selling stops paying just above P51.** Losing the availability payment is what does it.
- **Against homes that fall short, it never stops** at one event per period. An event takes only 8 kWh from each megawatt, so the fine for missing it is
  about 2 against 48 for standing ready. It would take twelve such events in four hours before some quantile stops paying.

So money alone would let us oversell, and the tariff is too mild to prevent it. We sell the P10 because the operator plans with what we promise: each
megawatt that is sold and not there is missing at the moment the largest unit trips. The price of that is not in the ledger.

All of this needs an event. In a period without one the ledger pays nobody for standing ready, whatever was sold: then keeping a megawatt ready
earns nothing at any quantile.

## The hard part: deciding once, with the right forecast

**Never two answers.** The period is the primary key of its auction. Order book, result and award are written in one transaction, and the award as
the exact bytes that go to Kafka. A second instance, or the same one after a crash, finds the row and leaves it. If the process
dies between sending and noting that it did, or two instances send at the same time, the same bytes arrive twice, which every reader must
expect anyway.

**Not too early.** A market that was down at the gate must decide like one that was not. The clock may already say that the gate has closed while
the forecast that counts is still unread in Kafka. So before an auction is held, `SeenEverythingAsync` in [`Kafka.cs`](src/Kafka.cs) asks Kafka where
each partition ends *now*, after the gate, and waits until it has read that far. If Kafka does not answer, nothing is decided.

**The clock may be ahead.** After a fast run a reader's clock is ahead until the next anchor is here ([ADR 0003](../../docs/adr/0003-one-clock.md)):
at speed 10 by nine times the delay. The gate then closes that much too early. The auction uses the newest forecast there is, and a revision
made in between, though before the gate, is `late`. We accept that. The period is sold once all the same, on a slightly older forecast. A market that waited for proof of
the time could miss the gate, and then the period would not be sold at all.

This is why the instances do not divide the partitions among themselves, as a Kafka consumer group would. Each needs the clock, and each must know by itself that
nothing is missing. All of them read everything, and reading a forecast twice changes nothing.

**No forecast is both used and late.** Every transaction takes the same advisory lock first. So a forecast is stored before the auction, which then
sees it, or after, and is late. PostgreSQL ends a transaction that sleeps for five seconds, so a frozen instance does not keep the lock.

## Run and test only this module

From this directory, with Docker. The compiler runs in the container, and the tests start Kafka and PostgreSQL beside it:

    docker run --rm -v "$PWD/../..":/ballast -w /ballast/services/market -v ballast-market-nuget:/root/.nuget/packages \
      -v /var/run/docker.sock:/var/run/docker.sock -e TESTCONTAINERS_HOST_OVERRIDE=host.docker.internal \
      --add-host host.docker.internal:host-gateway mcr.microsoft.com/dotnet/sdk:11.0.101-resolute dotnet test --project tests

`dotnet format --verify-no-changes` checks the format. All analyzers are on, and any warning fails the build.

| Claim | Test |
|---|---|
| Never more than the demand; nobody accepted above the price; one more cheap offer never raises it; order decides nothing | `AuctionTest`, on random books |
| Repeated and reordered forecasts change nothing | `StoreTest.Whatever_order…` |
| Twenty at once hold an auction once | `StoreTest.Many_at_once…` |
| Two instances killed at random over twenty periods: one award each, with the forecast that counts | `StoryTest` |

The last test prints how often it killed and how many messages came of it. One run on a busy laptop: `32 kills, 20 periods, 30 messages about them`,
and the copies of each award were the same to the byte.

In the platform: `./ballast up`, then `curl localhost:7470/v1/awards`.

### Memory

The container is limited to 200 MiB. Measured on 2026-12-22 (arm64, Docker Desktop) after the end-to-end test: 109 MiB in use, of which 81 MiB
belongs to the process and most of the rest is cached files, which the kernel can take back. The highest point was 190 MiB, cache included. It does not grow with the
number of homes, because the market reads forecasts and not homes.

    docker stats --no-stream ballast-market-1

## What it deliberately does not do

- **Model a real market.** There is one product, one buyer and no minimum size, and the competitors do not react to us. The order book proves that the clearing is right, not
  what a megawatt would earn.
- **Choose the quantile by profit.** The table above says why. If the ledger priced a broken promise by what it costs the island, this would be
  the place to use it.
- **Sell a period late.** If the market was down from the gate until the period started, nobody holds that auction. The same goes for periods that a jump of the
  scenario clock leaves behind.
- **Take an award back.** The contract has no message for it. If the fleet turns out weaker than its forecast, dispatch arms what it can, and the operator pays for standing ready only for that.
- **Survive the loss of its own database.** The later awards would come out the same from the same forecasts, but period 1 depends on which forecast was there first.
