using Confluent.Kafka;
using Google.Protobuf;

namespace Ballast.Market;

/// <summary>
/// The service, one step after another: read a message, hold the auctions whose gate has closed, send the awards that are not sent.
/// Whatever fails is logged, thrown away and started again from what PostgreSQL and Kafka hold.
/// </summary>
internal sealed partial class Trader(Store store, ScenarioClock clock, TimeProvider wall, string brokers, ILogger<Trader> log)
    : BackgroundService
{
    private static readonly TimeSpan Pause = TimeSpan.FromMilliseconds(200);
    private static readonly TimeSpan RetryAfter = TimeSpan.FromSeconds(1);
    private static readonly TimeSpan HealthyFor = TimeSpan.FromSeconds(15);

    private readonly HashSet<Period> _held = [];
    private long? _firstForecastSeen;
    private long _lastStep; // zero: none yet

    public bool Healthy => Interlocked.Read(ref _lastStep) is > 0 and var last && wall.GetElapsedTime(last) < HealthyFor;

    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        while (!stoppingToken.IsCancellationRequested)
        {
            try
            {
                await store.MigrateAsync();
                using var inputs = new Inputs(brokers, LogKafka);
                using var awards = new AwardTopic(brokers, LogKafka);
                inputs.Open();
                LogReading();
                while (!stoppingToken.IsCancellationRequested)
                {
                    await StepAsync(inputs, awards);
                    Interlocked.Exchange(ref _lastStep, wall.GetTimestamp());
                }
            }
#pragma warning disable CA1031 // Whatever it is, the answer is the same: say so and start again. Nothing is decided in memory.
            catch (Exception e)
#pragma warning restore CA1031
            {
                LogFailed(e);
                await Task.Delay(RetryAfter, wall, stoppingToken).ConfigureAwait(ConfigureAwaitOptions.SuppressThrowing);
            }
        }
    }

    private async Task StepAsync(Inputs inputs, AwardTopic awards)
    {
        if (inputs.Next(Pause) is { } message)
        {
            if (message.Topic == Inputs.Clock)
            {
                Follow(message);
            }
            else
            {
                await ReadAsync(message);
            }

            inputs.Done(message);
        }

        if (clock.NowUs is { } nowUs)
        {
            foreach (var period in Gate.Open(nowUs).Where(p => !_held.Contains(p)))
            {
                await HoldAsync(period, nowUs, inputs);
            }
        }

        foreach (var award in await store.UnsentAsync())
        {
            await awards.SendAsync(award);
            await store.SentAsync(award.Period);
            LogSent(new Period(award.Period).AwardId);
        }
    }

    private void Follow(ConsumeResult<Ignore, byte[]?> message)
    {
        try
        {
            clock.Follow(message.Anchor());
        }
        catch (Exception e) when (e is InvalidProtocolBufferException or ArgumentNullException)
        {
            LogSetAside("not a ClockAnchor", message.TopicPartitionOffset.ToString());
        }
    }

    private async Task ReadAsync(ConsumeResult<Ignore, byte[]?> message)
    {
        var origin = new Origin(message.Partition, message.Offset, message.Message.Value, message.Traceparent());
#pragma warning disable CA1508 // The rule does not know C# 15's unions yet: it takes every case for "always true".
        var reason = Message.Read(message.Message.Value) switch
        {
            Forecast forecast => await store.KeepAsync(forecast, origin) ? null : "late",
            Unusable unusable => await SetAsideAsync(origin, unusable.Reason),
            NotForUs => null,
        };
#pragma warning restore CA1508
        if (reason is not null)
        {
            Telemetry.SetAside(reason);
            LogSetAside(reason, message.TopicPartitionOffset.ToString());
        }
    }

    private async Task<string> SetAsideAsync(Origin origin, string reason)
    {
        await store.SetAsideAsync(origin, reason);
        return reason;
    }

    private async Task HoldAsync(Period period, long nowUs, Inputs inputs)
    {
        if (!await store.IsHeldAsync(period))
        {
            if ((Gate.ClosesAtStartUp(period) && !await GraceIsOverAsync(period)) || !await inputs.SeenEverythingAsync())
            {
                return;
            }

            if (await store.HoldAsync(period, nowUs) is { } result)
            {
                Telemetry.Sold(result);
                LogHeld(period.Number, result.BidW, result.SoldW, result.PriceMicros);
            }
        }

        _held.Add(period);
    }

    private async Task<bool> GraceIsOverAsync(Period period)
    {
        if (_firstForecastSeen is null && await store.HasForecastAsync(period))
        {
            _firstForecastSeen = wall.GetTimestamp();
        }

        return _firstForecastSeen is { } seen && wall.GetElapsedTime(seen) >= Gate.Grace;
    }

    [LoggerMessage(LogLevel.Information, "reading the clock and the forecasts")]
    private partial void LogReading();

    [LoggerMessage(LogLevel.Information, "auction {Period}: bid {BidW} W, sold {SoldW} W, everyone accepted gets {PriceMicros}")]
    private partial void LogHeld(int period, long bidW, long soldW, long priceMicros);

    [LoggerMessage(LogLevel.Information, "{Award} sent")]
    private partial void LogSent(string award);

    [LoggerMessage(LogLevel.Warning, "message at {Place} set aside: {Reason}")]
    private partial void LogSetAside(string reason, string place);

    [LoggerMessage(LogLevel.Warning, "Kafka client: {Reason}")]
    private partial void LogKafka(string reason);

    [LoggerMessage(LogLevel.Error, "step failed, starting again")]
    private partial void LogFailed(Exception e);
}
