using System.Diagnostics;
using Ballast.Contracts.Common.V1;
using Ballast.Contracts.Market.V1;
using Ballast.Contracts.Sim.V1;
using Confluent.Kafka;
using Confluent.Kafka.Admin;
using Dapper;
using Google.Protobuf;
using Npgsql;
using Testcontainers.Kafka;
using Testcontainers.PostgreSql;
using Xunit;
using Timestamp = Google.Protobuf.WellKnownTypes.Timestamp;

namespace Ballast.Market.Tests;

/// <summary>A real PostgreSQL and a real Kafka with the topics as the platform makes them, and what the neighbours would send.</summary>
public sealed class Surroundings : IAsyncLifetime
{
    private const string Awards = "market.awards.v1";
    private readonly PostgreSqlContainer _postgres = new PostgreSqlBuilder("postgres:18.7-trixie").Build();
    private readonly KafkaContainer _kafka = new KafkaBuilder("apache/kafka-native:4.4.0").Build();
    private IProducer<string, byte[]>? _producer;
    private IProducer<string, byte[]>? _forecaster;
    private long _clockRevision;

    public string Database => _postgres.GetConnectionString();
    public string Brokers => _kafka.GetBootstrapAddress();

    public async ValueTask InitializeAsync()
    {
        await Task.WhenAll(_postgres.StartAsync(), _kafka.StartAsync());
        _producer = new ProducerBuilder<string, byte[]>(new ProducerConfig { BootstrapServers = Brokers }).Build();
        _forecaster = new ProducerBuilder<string, byte[]>(
            new ProducerConfig { BootstrapServers = Brokers, TransactionalId = "forecast" }).Build();
        using var admin = new DependentAdminClientBuilder(_producer.Handle).Build();
        await admin.CreateTopicsAsync([Topic(Inputs.Clock, 1), Topic(Inputs.Forecasts, 6), Topic(Awards, 6)]);
        _forecaster.InitTransactions(TimeSpan.FromMinutes(1));

        static TopicSpecification Topic(string name, int partitions) => new()
        {
            Name = name,
            NumPartitions = partitions,
            Configs = new() { ["compression.type"] = "gzip" },
        };
    }

    public async ValueTask DisposeAsync()
    {
        _producer?.Dispose();
        _forecaster?.Dispose();
        await _postgres.DisposeAsync();
        await _kafka.DisposeAsync();
    }

    /// <summary>The scenario stands still at this moment until the next call. So a test decides what comes before a gate.</summary>
    public Task ClockAsync(long scenarioUs) => SendAsync(Inputs.Clock, "clock", new ClockAnchor
    {
        AnchorWall = Timestamp.FromDateTimeOffset(TimeProvider.System.GetUtcNow()),
        AnchorScenarioUs = scenarioUs,
        SpeedMilli = 0,
        Revision = ++_clockRevision,
    }.ToByteArray());

    /// <summary>In a Kafka transaction, like the real one. Its end takes an offset too, and no message is ever read there.</summary>
    internal async Task ForecastAsync(Forecast f, string scope = "fleet")
    {
        var forecast = new AvailabilityForecast
        {
            Meta = new Meta { MessageId = f.MessageId, EventTimeUs = f.MadeAtUs },
            Scope = scope,
            PeriodStartUs = f.Period.StartUs,
            PeriodEndUs = f.Period.EndUs,
            Quantiles = { new PowerQuantile { ProbabilityMilli = 100, PowerW = f.P10W } },
        };
        _forecaster!.BeginTransaction();
        await _forecaster.ProduceAsync(Inputs.Forecasts, new() { Key = scope, Value = forecast.ToByteArray() });
        _forecaster.CommitTransaction();
    }

    public Task SendAsync(string topic, string key, byte[] value) =>
        _producer!.ProduceAsync(topic, new() { Key = key, Value = value });

    /// <summary>Every message about an award that Kafka holds now, in the order written.</summary>
    public IReadOnlyList<(string Key, byte[] Value)> SentAwards()
    {
        using var consumer = new ConsumerBuilder<string, byte[]>(
            new ConsumerConfig { BootstrapServers = Brokers, GroupId = "test", EnablePartitionEof = true }).Build();
        consumer.Assign(Enumerable.Range(0, 6).Select(p => new TopicPartitionOffset(Awards, p, Offset.Beginning)));
        var found = new List<(string, byte[])>();
        for (var open = 6; open > 0;)
        {
            var result = consumer.Consume(TimeSpan.FromSeconds(30)) ?? throw new TimeoutException("Kafka does not answer");
            if (result.IsPartitionEOF)
            {
                open--;
            }
            else
            {
                found.Add((result.Message.Key, result.Message.Value));
            }
        }

        return found;
    }

    public async Task<T?> AskAsync<T>(string sql, object? arguments = null)
    {
        await using var db = new NpgsqlConnection(Database);
        return await db.ExecuteScalarAsync<T>(sql, arguments);
    }

    /// <summary>Generous, because the machine may be busy.</summary>
    public static async Task UntilAsync(string what, Func<Task<bool>> isSo)
    {
        var start = Stopwatch.StartNew();
        while (!await isSo())
        {
            Assert.True(start.Elapsed < TimeSpan.FromMinutes(2), $"not within two minutes: {what}");
            await Task.Delay(50);
        }
    }
}
