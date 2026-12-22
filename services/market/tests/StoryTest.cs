using System.Collections.Concurrent;
using System.Diagnostics;
using System.Text.Json;
using Ballast.Contracts.Market.V1;
using Npgsql;
using Xunit;

namespace Ballast.Market.Tests;

/// <summary>Two real processes against real Kafka and PostgreSQL, killed without warning for as long as the story runs.</summary>
public sealed class StoryTest(Surroundings around, ITestOutputHelper output) : IClassFixture<Surroundings>, IDisposable
{
    private const int Periods = 20;
    private readonly ConcurrentDictionary<int, Process> _running = [];
    private readonly ConcurrentQueue<string> _said = [];

    /// <summary>However the story ends, no process outlives it, and what went wrong inside them can be read.</summary>
    public void Dispose()
    {
        foreach (var process in _running.Values)
        {
            process.Kill();
            process.Dispose();
        }

        foreach (var line in _said.Where(l => l.Contains("\"level\":\"error\"", StringComparison.Ordinal)).Take(10).Concat(_said.TakeLast(20)))
        {
            output.WriteLine(line[..Math.Min(line.Length, 400)]);
        }
    }

    [Fact]
    public async Task Killed_at_any_moment_every_period_is_sold_once_with_the_forecast_that_counts()
    {
        var expected = new Dictionary<int, long>();
        var kills = 0;
        using var enough = new CancellationTokenSource();
        await around.ClockAsync(0);
        await around.SendAsync(Inputs.Clock, "clock", [0xff]);
        await around.SendAsync(Inputs.Forecasts, "fleet", [0xff]);
        await around.ForecastAsync(new("display", new(1), 0, 1), "district-01");
        await around.ForecastAsync(new("nul\0", new(1), 0, 1));
        await around.ForecastAsync(new("first", new(1), 0, 50_000_000));
        expected[1] = 40_000_000;
        var killers = new[] { KillAndRestartAsync(7471), KillAndRestartAsync(7472) };

        for (var number = 2; number <= Periods; number++)
        {
            await UntilHeldAsync(number - 1, killers);
            var period = new Period(number);
            var gateUs = period.StartUs - Gate.LeadUs;
            var newest = new Forecast($"{number}-newest", period, gateUs, Random.Shared.Next(12, 40) * 1_000_000L);
            var older = new Forecast($"{number}-older", period, gateUs - 1, 1_000_000);
            foreach (var forecast in Random.Shared.Next(2) == 0 ? [older, newest, older, newest] : (Forecast[])[newest, older, newest])
            {
                await around.ForecastAsync(forecast);
            }

            await around.ForecastAsync(new($"{number}-late", period, gateUs + 1, 2_000_000));
            expected[number] = newest.P10W;
            await around.ClockAsync(gateUs);
        }

        await UntilHeldAsync(Periods, killers);
        await enough.CancelAsync();
        var last = await Task.WhenAll(killers);
        await Surroundings.UntilAsync("every award is sent", async () => await around.AskAsync<long>("select count(*) from awards where not sent") == 0);
        await Surroundings.UntilAsync("every message is read", async () =>
            await around.AskAsync<long>("select count(*) from set_aside") == Periods - 1 + 2);

        var sent = around.SentAwards();
        output.WriteLine($"{kills} kills, {Periods} periods, {sent.Count} messages about them");
        Assert.True(kills > 0);
        Assert.Equal(expected.Keys.Order().Select(n => $"award-{n}"), sent.Select(s => s.Key).Distinct().OrderBy(k => k.Length).ThenBy(k => k));
        foreach (var copies in sent.GroupBy(s => s.Key))
        {
            var award = Award.Parser.ParseFrom(copies.First().Value);
            Assert.All(copies, copy => Assert.Equal(copies.First().Value, copy.Value));
            Assert.Equal(expected[Period.At(award.PeriodStartUs).Number], award.AwardedW);
        }

        var first = Award.Parser.ParseFrom(sent.First(s => s.Key == "award-1").Value);
        Assert.Equal((12_000_000, 180_000_000, "ISL"), (first.AvailabilityPriceMicrosPerMwH, first.UtilisationPriceMicrosPerMwh, first.Currency));
        Assert.Equal((0, 4 * Period.HourUs), (first.PeriodStartUs, first.PeriodEndUs));

        await CheckHttpAsync(7471);
        foreach (var process in last)
        {
            await StopAsync(process);
        }

        async Task<Process> KillAndRestartAsync(int port)
        {
            var (process, reading) = Start(port);
            while (true)
            {
                try
                {
                    // Counted from the moment it reads Kafka: on a busy machine none would live long enough to do anything.
                    await reading.WaitAsync(TimeSpan.FromMinutes(1), enough.Token);
                    await Task.Delay(Random.Shared.Next(4000), enough.Token);
                }
                catch (OperationCanceledException)
                {
                    return process;
                }

                _said.Enqueue($"kill {process.Id}, exited already: {process.HasExited}");
                process.Kill(); // SIGKILL: no goodbye
                await process.WaitForExitAsync(TestContext.Current.CancellationToken);
                _said.Enqueue($"{process.Id} ended with {process.ExitCode}");
                Forget(process);
                Interlocked.Increment(ref kills);
                (process, reading) = Start(port);
            }
        }
    }

    private Task UntilHeldAsync(int number, Task[] killers) => Surroundings.UntilAsync($"period {number} is held", async () =>
    {
        await Task.WhenAll(killers.Where(k => k.IsFaulted)); // if they cannot go on, say why and do not wait
        return await around.AskAsync<bool>("select to_regclass('auctions') is not null")
            && await around.AskAsync<bool>("select exists (select from auctions where period = @number)", new { number });
    });

    private (Process Process, Task Reading) Start(int port)
    {
        var start = new ProcessStartInfo("dotnet", [Path.Combine(AppContext.BaseDirectory, "market.dll")]) { RedirectStandardOutput = true };
        start.Environment["ASPNETCORE_HTTP_PORTS"] = $"{port}";
        start.Environment["BALLAST_HOMES"] = "10000";
        start.Environment["BALLAST_SCENARIO"] = Island.Toml;
        start.Environment["KAFKA_BROKERS"] = around.Brokers;
        start.Environment["MARKET_DB"] = around.Database;
        start.Environment["MARKET_DB_PASSWORD"] = new NpgsqlConnectionStringBuilder(around.Database).Password;
        var process = Process.Start(start)!;
        var reading = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        process.OutputDataReceived += (_, line) =>
        {
            _said.Enqueue($"{port} {line.Data}");
            if (line.Data?.Contains("reading the clock", StringComparison.Ordinal) == true)
            {
                reading.TrySetResult();
            }
        };
        process.BeginOutputReadLine();
        _running[process.Id] = process;
        _said.Enqueue($"start {process.Id} on {port}");
        return (process, reading.Task);
    }

    private void Forget(Process process)
    {
        _running.TryRemove(process.Id, out _);
        process.Dispose();
    }

    private static async Task CheckHttpAsync(int port)
    {
        using var http = new HttpClient { BaseAddress = new($"http://localhost:{port}") };
        await Surroundings.UntilAsync("healthy", async () =>
        {
            try
            {
                return (await http.GetAsync(new Uri("/healthz", UriKind.Relative))).IsSuccessStatusCode;
            }
            catch (HttpRequestException)
            {
                return false;
            }
        });
        var awards = await http.GetFromJsonAsync<JsonElement>("/v1/awards", TestContext.Current.CancellationToken);
        Assert.Equal(Periods, awards.GetArrayLength());
        Assert.Equal("award-1", awards[0].GetProperty("award_id").GetString());

        // What a person would do with the order book: add up from the top until the demand is met.
        var auction = await http.GetFromJsonAsync<JsonElement>("/v1/auctions/2", TestContext.Current.CancellationToken);
        var (open, price) = (auction.GetProperty("demand_w").GetInt64(), 0L);
        foreach (var offer in auction.GetProperty("synthetic_order_book").EnumerateArray())
        {
            var taken = Math.Min(open, offer.GetProperty("power_w").GetInt64());
            Assert.Equal(taken, offer.GetProperty("accepted_w").GetInt64());
            price = taken > 0 ? offer.GetProperty("price_micros").GetInt64() : price;
            open -= taken;
        }

        Assert.Equal(price, auction.GetProperty("clearing_price_micros").GetInt64());
        Assert.Equal("2-newest", auction.GetProperty("forecast").GetProperty("message_id").GetString());
        Assert.Equal(1, auction.GetProperty("late_forecasts").GetInt64());
        var missing = await http.GetAsync(new Uri("/v1/auctions/999", UriKind.Relative), TestContext.Current.CancellationToken);
        Assert.Equal(System.Net.HttpStatusCode.NotFound, missing.StatusCode);
    }

    private async Task StopAsync(Process process)
    {
        using var kill = Process.Start("/bin/sh", ["-c", $"kill -TERM {process.Id}"]);
        using var tenSeconds = new CancellationTokenSource(TimeSpan.FromSeconds(10));
        await process.WaitForExitAsync(tenSeconds.Token);
        Assert.Equal(0, process.ExitCode);
        Forget(process);
    }
}
