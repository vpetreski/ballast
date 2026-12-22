package main

import (
	"context"
	"errors"
	"io"
	"log/slog"
	"os"
	"time"

	"go.opentelemetry.io/contrib/bridges/otelslog"
	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/attribute"
	"go.opentelemetry.io/otel/exporters/otlp/otlplog/otlploghttp"
	"go.opentelemetry.io/otel/exporters/otlp/otlpmetric/otlpmetrichttp"
	"go.opentelemetry.io/otel/exporters/otlp/otlptrace/otlptracehttp"
	"go.opentelemetry.io/otel/metric"
	"go.opentelemetry.io/otel/propagation"
	sdklog "go.opentelemetry.io/otel/sdk/log"
	sdkmetric "go.opentelemetry.io/otel/sdk/metric"
	"go.opentelemetry.io/otel/sdk/resource"
	sdktrace "go.opentelemetry.io/otel/sdk/trace"
)

const scope = "github.com/vpetreski/ballast/services/gateway"

// startTelemetry returns the logger and a function that sends what is left. Without an OTLP endpoint only the log lines
// on out remain: the global OpenTelemetry providers do nothing by default.
func startTelemetry(ctx context.Context, out io.Writer) (*slog.Logger, func(context.Context) error, error) {
	lines := slog.NewJSONHandler(out, &slog.HandlerOptions{ReplaceAttr: func(_ []string, a slog.Attr) slog.Attr {
		if a.Key == slog.TimeKey {
			a.Key = "ts"
		}
		return a
	}}).WithAttrs([]slog.Attr{slog.String("service", "gateway")})
	if os.Getenv("OTEL_EXPORTER_OTLP_ENDPOINT") == "" {
		return slog.New(lines), func(context.Context) error { return nil }, nil
	}

	// Told on standard output only: a report about a lost log line must not become the next lost log line.
	otel.SetErrorHandler(otel.ErrorHandlerFunc(func(err error) { slog.New(lines).Warn("telemetry", "error", err) }))
	self := resource.NewSchemaless(attribute.String("service.name", "gateway"))
	spans, err := otlptracehttp.New(ctx)
	if err != nil {
		return nil, nil, err
	}
	numbers, err := otlpmetrichttp.New(ctx)
	if err != nil {
		return nil, nil, err
	}
	records, err := otlploghttp.New(ctx)
	if err != nil {
		return nil, nil, err
	}
	traces := sdktrace.NewTracerProvider(sdktrace.WithBatcher(spans), sdktrace.WithResource(self))
	metrics := sdkmetric.NewMeterProvider(sdkmetric.WithReader(sdkmetric.NewPeriodicReader(numbers)), sdkmetric.WithResource(self))
	logs := sdklog.NewLoggerProvider(sdklog.WithProcessor(sdklog.NewBatchProcessor(records)), sdklog.WithResource(self))
	otel.SetTracerProvider(traces)
	otel.SetMeterProvider(metrics)
	otel.SetTextMapPropagator(propagation.TraceContext{})
	log := slog.New(slog.NewMultiHandler(lines, otelslog.NewHandler(scope, otelslog.WithLoggerProvider(logs))))
	return log, func(ctx context.Context) error {
		return errors.Join(traces.Shutdown(ctx), metrics.Shutdown(ctx), logs.Shutdown(ctx))
	}, nil
}

type metrics struct {
	streams  metric.Int64UpDownCounter
	readings metric.Int64Counter
	evidence metric.Float64Histogram
	rejects  metric.Int64Counter
	orders   metric.Int64Counter
}

func newMetrics() (*metrics, error) {
	m, meter := &metrics{}, otel.Meter(scope)
	var errs [5]error
	m.streams, errs[0] = meter.Int64UpDownCounter("ballast.gateway.streams",
		metric.WithDescription("Concentrators connected now"))
	m.readings, errs[1] = meter.Int64Counter("ballast.gateway.readings",
		metric.WithDescription("Live readings, by outcome: sent or dropped"))
	m.evidence, errs[2] = meter.Float64Histogram("ballast.gateway.evidence.duration", metric.WithUnit("s"),
		metric.WithDescription("From frame received to Durable sent, by topic"),
		metric.WithExplicitBucketBoundaries(.001, .0025, .005, .01, .025, .05, .1, .25, .5, 1, 2.5, 5, 10, 60))
	m.rejects, errs[3] = meter.Int64Counter("ballast.gateway.rejected",
		metric.WithDescription("Frames and orders not accepted, by reason"))
	m.orders, errs[4] = meter.Int64Counter("ballast.gateway.orders",
		metric.WithDescription("Orders sent to concentrators"))
	return m, errors.Join(errs[:]...)
}

func (m *metrics) live(sent, dropped int64) {
	m.readings.Add(context.Background(), sent, metric.WithAttributes(attribute.String("outcome", "sent")))
	m.readings.Add(context.Background(), dropped, metric.WithAttributes(attribute.String("outcome", "dropped")))
}

func (m *metrics) kept(topic string, took time.Duration) {
	m.evidence.Record(context.Background(), took.Seconds(), metric.WithAttributes(attribute.String("topic", topic)))
}

func (m *metrics) rejected(why error) {
	m.rejects.Add(context.Background(), 1, metric.WithAttributes(attribute.String("reason", why.Error())))
}
