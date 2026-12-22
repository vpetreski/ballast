using System.Diagnostics;
using System.Diagnostics.Metrics;
using System.Text.Json;
using Microsoft.Extensions.Logging.Abstractions;
using Microsoft.Extensions.Logging.Console;
using OpenTelemetry;
using OpenTelemetry.Exporter;
using OpenTelemetry.Resources;

namespace Ballast.Market;

/// <summary>Traces, metrics and logs over OTLP when the platform asks for them, and nothing at all when it does not.</summary>
internal static class Telemetry
{
    private const string Name = "market";
    private static readonly ActivitySource Source = new(Name);
    private static readonly Meter Meter = new(Name);
    private static readonly Counter<long> SetAsideCount = Meter.CreateCounter<long>("market.inputs.set_aside");
    private static readonly Gauge<long> SoldW = Meter.CreateGauge<long>("market.sold", "W");
    private static readonly Gauge<long> Price = Meter.CreateGauge<long>("market.clearing_price", "{millionth of ISL}/MW/h");

    public static void SetAside(string reason) => SetAsideCount.Add(1, new KeyValuePair<string, object?>("reason", reason));

    public static void Sold(Held result)
    {
        SoldW.Record(result.SoldW);
        Price.Record(result.PriceMicros);
    }

    /// <summary>A new trace for a new step of the story, linked to the one that caused it. Null when nobody listens.</summary>
    public static Activity? Step(string name, string? cause) => Source.StartActivity(
        ActivityKind.Internal,
        name: name,
        links: ActivityContext.TryParse(cause, null, out var before) ? [new(before)] : []);

    public static void AddTelemetry(this WebApplicationBuilder app)
    {
        app.Logging.ClearProviders().AddConsole(o => o.FormatterName = JsonLines.FormatterName)
            .AddConsoleFormatter<JsonLines, ConsoleFormatterOptions>();
        app.Logging.AddFilter("Microsoft", LogLevel.Warning);
        if (string.IsNullOrEmpty(app.Configuration["OTEL_EXPORTER_OTLP_ENDPOINT"]))
        {
            return;
        }

        app.Services.Configure<OtlpExporterOptions>(o => o.Protocol = OtlpExportProtocol.HttpProtobuf);
        app.Services.AddOpenTelemetry()
            .ConfigureResource(r => r.AddService(Name))
            .WithTracing(t => t.AddSource(Name))
            .WithMetrics(m => m.AddMeter(Name))
            .WithLogging(null, o => o.IncludeFormattedMessage = true)
            .UseOtlpExporter();
    }
}

/// <summary>One JSON object per line on standard output.</summary>
internal sealed class JsonLines(TimeProvider wall) : ConsoleFormatter(FormatterName)
{
    public const string FormatterName = "lines";

    public override void Write<TState>(in LogEntry<TState> logEntry, IExternalScopeProvider? scopeProvider, TextWriter textWriter)
    {
        using var buffer = new MemoryStream();
        using (var json = new Utf8JsonWriter(buffer))
        {
            json.WriteStartObject();
            json.WriteString("ts", wall.GetUtcNow());
            json.WriteString("level", logEntry.LogLevel switch
            {
                LogLevel.Information => "info",
                LogLevel.Warning => "warn",
                LogLevel.Critical => "error",
                var other => other.ToString().ToLowerInvariant(),
            });
            json.WriteString("service", "market");
            json.WriteString("msg", logEntry.Formatter(logEntry.State, null));
            foreach (var (name, value) in logEntry.State as IEnumerable<KeyValuePair<string, object?>> ?? [])
            {
                if (name is not "{OriginalFormat}")
                {
                    var field = JsonNamingPolicy.SnakeCaseLower.ConvertName(name);
                    if (value is int or long)
                    {
                        json.WriteNumber(field, Convert.ToInt64(value, null));
                    }
                    else
                    {
                        json.WriteString(field, value?.ToString());
                    }
                }
            }

            if (logEntry.Exception is { } e)
            {
                json.WriteString("error", e.ToString());
            }

            json.WriteEndObject();
        }

        textWriter.WriteLine(System.Text.Encoding.UTF8.GetString(buffer.ToArray()));
    }
}
