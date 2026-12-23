// Command gateway is the front door for the homes: one gRPC stream per concentrator, Kafka behind it.
package main

import (
	"cmp"
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"net"
	"net/http"
	"os"
	"os/signal"
	"sync/atomic"
	"syscall"
	"time"

	"github.com/twmb/franz-go/pkg/kgo"
	"github.com/twmb/franz-go/plugin/kotel"
	"go.opentelemetry.io/otel"
	"go.opentelemetry.io/otel/trace"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials"
	"google.golang.org/grpc/keepalive"
	"google.golang.org/protobuf/proto"

	gatewayv1 "github.com/vpetreski/ballast/contracts/gen/go/ballast/gateway/v1"
	simv1 "github.com/vpetreski/ballast/contracts/gen/go/ballast/sim/v1"
)

// drainTime leaves two of the ten seconds the platform gives us for closing the clients.
const drainTime = 8 * time.Second

type config struct{ brokers, keys, health, devices string }

func main() {
	cfg := config{brokers: cmp.Or(os.Getenv("KAFKA_BROKERS"), "kafka:9092"), keys: "/keys", health: ":7420", devices: ":7421"}
	if len(os.Args) == 2 && os.Args[1] == "healthy" { // the container has no shell and no curl
		os.Exit(askHealth(cfg.health))
	}
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGTERM, syscall.SIGINT)
	defer stop()
	log, flush, err := startTelemetry(ctx, os.Stdout)
	if err == nil {
		err = run(ctx, cfg, log)
		late, cancel := context.WithTimeout(context.Background(), time.Second)
		defer cancel()
		_ = flush(late) // telemetry that cannot leave in a second is not worth a slow stop
	}
	if err != nil {
		slog.New(slog.NewJSONHandler(os.Stdout, nil)).Error("gateway failed", "service", "gateway", "error", err)
		os.Exit(1) //nolint:gocritic // nothing deferred matters any more
	}
}

func run(ctx context.Context, cfg config, log *slog.Logger) error {
	keys, err := loadKeys(cfg.keys + "/public/keys.csv")
	if err != nil {
		return err
	}
	identity, err := serverTLS(cfg.keys)
	if err != nil {
		return err
	}
	metrics, err := newMetrics()
	if err != nil {
		return err
	}
	working, abandon := context.WithCancel(context.Background()) // outlives ctx: draining still needs Kafka
	defer abandon()
	k, err := newKafka(working, cfg.brokers, log)
	if err != nil {
		return err
	}
	defer k.close()
	g := newGateway(keys, k, metrics, log)

	var ready atomic.Bool
	health := &http.Server{Addr: cfg.health, ReadHeaderTimeout: time.Second, Handler: healthHandler(&ready, k)}
	failed := make(chan error, 3)
	go func() { failed <- health.ListenAndServe() }()
	defer health.Close() //nolint:errcheck // stopping anyway
	// When this ends us, whoever started us starts us again, and every home reconnects.
	go func() { failed <- k.replaced(working) }()

	caughtUp := make(chan struct{})
	go k.follow(working, func(r *kgo.Record) { g.consume(r, ready.Load()) }, func() { close(caughtUp) })
	select {
	case <-caughtUp:
	case err := <-failed:
		return err
	case <-ctx.Done():
		return nil
	}

	// The door opens only now: a home that connected earlier could be given an order that a later record supersedes.
	door, err := (&net.ListenConfig{}).Listen(ctx, "tcp", cfg.devices)
	if err != nil {
		return err
	}
	server := grpc.NewServer(
		grpc.Creds(credentials.NewTLS(identity)),
		grpc.MaxRecvMsgSize(512<<10), // half of what Kafka takes, so no accepted frame can be too large for it
		grpc.MaxConcurrentStreams(1000),
		// Fixed windows: what a paused stream can leave in our memory. The library would grow them to 16 MiB each.
		grpc.StaticStreamWindowSize(256<<10), grpc.StaticConnWindowSize(1<<20),
		// A dead concentrator is noticed in 30 s. No hurry: it harms nobody, and cutting one that only stalled makes it send
		// everything unconfirmed again. One that pings us is welcome.
		grpc.KeepaliveParams(keepalive.ServerParameters{Time: 10 * time.Second, Timeout: 20 * time.Second}),
		grpc.KeepaliveEnforcementPolicy(keepalive.EnforcementPolicy{MinTime: time.Second, PermitWithoutStream: true}),
	)
	gatewayv1.RegisterDeviceGatewayServiceServer(server, g)
	go func() { failed <- server.Serve(door) }()
	ready.Store(true)
	log.Info("ready", "devices", door.Addr().String(), "homes_with_orders", g.board.homesWithOrders())

	select {
	case err := <-failed:
		return err
	case <-ctx.Done():
	}
	log.Info("draining")
	ready.Store(false)
	close(g.draining)
	timeout := time.AfterFunc(drainTime, server.Stop) // what is still unconfirmed stays in the homes and comes again
	defer timeout.Stop()
	server.GracefulStop()
	log.Info("stopped")
	return nil
}

func serverTLS(keys string) (*tls.Config, error) {
	own, err := tls.LoadX509KeyPair(keys+"/gateway/server.crt", keys+"/gateway/server.key")
	if err != nil {
		return nil, err
	}
	ca, err := os.ReadFile(keys + "/public/ca.crt") //nolint:gosec // the path is configuration, not input
	if err != nil {
		return nil, err
	}
	pool := x509.NewCertPool()
	if !pool.AppendCertsFromPEM(ca) {
		return nil, errors.New("ca.crt holds no certificate")
	}
	return &tls.Config{
		Certificates: []tls.Certificate{own}, ClientCAs: pool,
		ClientAuth: tls.RequireAndVerifyClientCert, MinVersion: tls.VersionTLS13,
	}, nil
}

// consume takes one record of the order or clock topic. One that can never be read is counted, logged with its place in
// Kafka, where it stays for seven days, and left behind.
func (g *gateway) consume(r *kgo.Record, live bool) {
	var err error
	if r.Topic == "sim.clock.v1" {
		anchor := &simv1.ClockAnchor{}
		if err = proto.Unmarshal(r.Value, anchor); err == nil {
			g.clock.set(anchor)
			return
		}
		err = unreadable
	} else {
		var o *order
		if o, err = openOrder(g.keys, r.Value); err == nil {
			if live { // the history would be thousands of spans about the past
				defer routeSpan(r).End()
			}
			g.board.publish(o)
			return
		}
	}
	g.metrics.rejected(err)
	g.log.Warn("record rejected", "reason", err.Error(), "topic", r.Topic, "partition", r.Partition, "offset", r.Offset)
}

// routeSpan is a trace of its own, linked to the one that wrote the order.
func routeSpan(r *kgo.Record) trace.Span {
	from := otel.GetTextMapPropagator().Extract(context.Background(), kotel.NewRecordCarrier(r))
	_, span := otel.Tracer(scope).Start(from, "route order", trace.WithNewRoot(), trace.WithLinks(trace.LinkFromContext(from)))
	return span
}

func healthHandler(ready *atomic.Bool, k *kafka) http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, r *http.Request) {
		state, code := "ok", http.StatusOK
		if !ready.Load() {
			state, code = "not serving: reading the order history, or stopping", http.StatusServiceUnavailable
		} else if err := k.check(r.Context()); err != nil {
			state, code = err.Error(), http.StatusServiceUnavailable
		}
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(code)
		_ = json.NewEncoder(w).Encode(map[string]string{"status": state, "service": "gateway"})
	})
	return mux
}

func askHealth(addr string) int {
	client := http.Client{Timeout: 3 * time.Second}
	answer, err := client.Get(fmt.Sprintf("http://127.0.0.1%s/healthz", addr)) //nolint:noctx // the client has a timeout
	if err != nil {
		return 1
	}
	defer answer.Body.Close() //nolint:errcheck // the process ends here
	if answer.StatusCode != http.StatusOK {
		return 1
	}
	return 0
}
