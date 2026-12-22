using System.Text.Json;
using Ballast.Market;
using Npgsql;

var app = WebApplication.CreateSlimBuilder(args);
var settings = app.Configuration;
app.AddTelemetry();
app.Services.Configure<HostOptions>(o => o.ShutdownTimeout = TimeSpan.FromSeconds(8));
app.Services.ConfigureHttpJsonOptions(o =>
{
    o.SerializerOptions.PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower;
    o.SerializerOptions.TypeInfoResolverChain.Insert(0, MarketJson.Default);
});

app.Services.AddSingleton(TimeProvider.System);
app.Services.AddSingleton(Scenario.Read(
    await File.ReadAllTextAsync(settings["BALLAST_SCENARIO"] ?? "/app/island.toml"),
    settings.GetValue("BALLAST_HOMES", 50L)));
app.Services.AddSingleton(_ => new NpgsqlDataSourceBuilder(settings["MARKET_DB"] ?? "Host=postgres;Database=market;Username=market")
{
    ConnectionStringBuilder =
    {
        Password = settings["MARKET_DB_PASSWORD"],
        MaxPoolSize = 4,
        GssEncryptionMode = GssEncryptionMode.Disable, // the image has no Kerberos to try
        // An instance that freezes inside a transaction holds the lock that all others wait for. PostgreSQL ends it.
        Options = "-c idle_in_transaction_session_timeout=5000",
    },
}.Build());
app.Services.AddSingleton<ScenarioClock>();
app.Services.AddSingleton<Store>();
app.Services.AddSingleton(s =>
    ActivatorUtilities.CreateInstance<Trader>(s, settings["KAFKA_BROKERS"] ?? "kafka:9092"));
app.Services.AddHostedService(s => s.GetRequiredService<Trader>());

var market = app.Build();
market.MapMarket();
await market.RunAsync();
