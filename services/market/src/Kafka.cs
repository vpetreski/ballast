using System.Text;
using Ballast.Contracts.Sim.V1;
using Confluent.Kafka;
using Confluent.Kafka.Admin;

namespace Ballast.Market;

/// <summary>
/// Reads both topics whole. Every instance needs the clock and must know by itself that it has seen every forecast, so the instances do
/// not share the partitions out: each reads all of them, and the database makes reading one twice harmless.
/// </summary>
internal sealed class Inputs : IDisposable
{
    public const string Clock = "sim.clock.v1";
    public const string Forecasts = "forecast.availability.v1";
    private static readonly TimeSpan Patience = TimeSpan.FromSeconds(10);

    private readonly IConsumer<Ignore, byte[]?> _consumer;
    private readonly IAdminClient _admin;
    private readonly Dictionary<TopicPartition, long> _next = [];
    private readonly HashSet<TopicPartition> _atEnd = [];

    public Inputs(string brokers, Action<string> report)
    {
        _consumer = new ConsumerBuilder<Ignore, byte[]?>(new ConsumerConfig
        {
            BootstrapServers = brokers,
            GroupId = "market",
            AutoOffsetReset = AutoOffsetReset.Earliest,
            EnableAutoOffsetStore = false, // an offset is stored after the database has the message
            EnablePartitionEof = true,
        }).SetErrorHandler((_, e) => report(e.Reason)).SetLogHandler((_, line) => report(line.Message)).Build();
        _admin = new DependentAdminClientBuilder(_consumer.Handle).Build();
    }

    public void Open() => _consumer.Assign([.. Partitions(Clock, Offset.Beginning), .. Partitions(Forecasts, Offset.Stored)]);

    /// <summary>Null if nothing came in time.</summary>
    public ConsumeResult<Ignore, byte[]?>? Next(TimeSpan patience)
    {
        var result = _consumer.Consume(patience);
        if (result is null)
        {
            return null;
        }

        _next[result.TopicPartition] = result.Offset + (result.IsPartitionEOF ? 0 : 1);
        if (result.IsPartitionEOF)
        {
            _atEnd.Add(result.TopicPartition);
            return null;
        }

        _atEnd.Remove(result.TopicPartition);
        return result;
    }

    public void Done(ConsumeResult<Ignore, byte[]?> message)
    {
        if (message.Topic == Forecasts)
        {
            _consumer.StoreOffset(message);
        }
    }

    /// <summary>
    /// Have we read everything that is in Kafka now? Asked once the gate has closed, so that a market that was down or slow decides
    /// with the same forecasts as one that was not. Fails if Kafka does not answer: then nobody can know.
    /// The question waits up to half a second behind the consumer's own long poll. So it is one for all partitions, and it is not
    /// asked while there is obviously more to read.
    /// </summary>
    public async Task<bool> SeenEverythingAsync()
    {
        if (_atEnd.Count < _consumer.Assignment.Count)
        {
            return false;
        }

        var ends = await _admin.ListOffsetsAsync(
            _consumer.Assignment.Select(p => new TopicPartitionOffsetSpec { TopicPartition = p, OffsetSpec = OffsetSpec.Latest() }),
            new() { RequestTimeout = Patience });
        return ends.ResultInfos.Select(r => r.TopicPartitionOffsetError).All(end =>
            _next.TryGetValue(end.TopicPartition, out var next) && next >= end.Offset);
    }

    public void Dispose()
    {
        _admin.Dispose();
        _consumer.Close();
        _consumer.Dispose();
    }

    private IEnumerable<TopicPartitionOffset> Partitions(string topic, Offset from)
    {
        var found = _admin.GetMetadata(topic, Patience).Topics.Single().Partitions;
        return found.Count > 0
            ? found.Select(p => new TopicPartitionOffset(topic, p.PartitionId, from))
            : throw new InvalidOperationException($"topic {topic} does not exist yet");
    }
}

internal sealed class AwardTopic(string brokers, Action<string> report) : IDisposable
{
    private const string Name = "market.awards.v1";

    private readonly IProducer<string, byte[]> _producer = new ProducerBuilder<string, byte[]>(new ProducerConfig
    {
        BootstrapServers = brokers,
        EnableIdempotence = true,
        CompressionType = CompressionType.Gzip,
        MessageTimeoutMs = 5000, // give up early enough to stop within ten seconds; the award stays unsent and is tried again
    }).SetErrorHandler((_, e) => report(e.Reason)).SetLogHandler((_, line) => report(line.Message)).Build();

    /// <summary>Returns when Kafka has it, throws if it did not take it.</summary>
    public Task SendAsync(Unsent award)
    {
        var headers = new Headers();
        if (award.Traceparent is { } cause)
        {
            headers.Add("traceparent", Encoding.ASCII.GetBytes(cause));
        }

        return _producer.ProduceAsync(
            Name, new() { Key = new Period(award.Period).AwardId, Value = award.Message, Headers = headers });
    }

    public void Dispose() => _producer.Dispose();
}

internal static class Messages
{
    public static string? Traceparent(this ConsumeResult<Ignore, byte[]?> message) =>
        message.Message.Headers.TryGetLastBytes("traceparent", out var value) ? Encoding.ASCII.GetString(value) : null;

    public static ClockAnchor Anchor(this ConsumeResult<Ignore, byte[]?> message) => ClockAnchor.Parser.ParseFrom(message.Message.Value);
}
