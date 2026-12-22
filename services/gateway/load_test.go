//go:build integration

package main

import (
	"context"
	"fmt"
	"math"
	"net/http"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/twmb/franz-go/pkg/kadm"
	"github.com/twmb/franz-go/pkg/kgo"
	"go.opentelemetry.io/otel"
	sdkmetric "go.opentelemetry.io/otel/sdk/metric"
	"go.opentelemetry.io/otel/sdk/metric/metricdata"

	gatewayv1 "github.com/vpetreski/ballast/contracts/gen/go/ballast/gateway/v1"
)

// meter reads the gateway's own metrics. Exponential buckets are at most 5 % wide here, so a quantile is that exact.
func meter() *sdkmetric.ManualReader {
	reader := sdkmetric.NewManualReader(sdkmetric.WithTemporalitySelector(
		func(sdkmetric.InstrumentKind) metricdata.Temporality { return metricdata.DeltaTemporality }))
	otel.SetMeterProvider(sdkmetric.NewMeterProvider(sdkmetric.WithReader(reader), sdkmetric.WithView(sdkmetric.NewView(
		sdkmetric.Instrument{Name: "ballast.gateway.evidence.duration"},
		sdkmetric.Stream{Aggregation: sdkmetric.AggregationBase2ExponentialHistogram{MaxSize: 160, MaxScale: 4}}))))
	return reader
}

// report logs what happened since the last call.
func report(t *testing.T, reader *sdkmetric.ManualReader, phase string) {
	t.Helper()
	var all metricdata.ResourceMetrics
	if err := reader.Collect(context.Background(), &all); err != nil {
		t.Fatal(err)
	}
	for _, scope := range all.ScopeMetrics {
		for _, m := range scope.Metrics {
			switch data := m.Data.(type) {
			case metricdata.ExponentialHistogram[float64]:
				for _, p := range data.DataPoints {
					topic, _ := p.Attributes.Value("topic")
					t.Logf("%s: %d frames of %s, received to Durable p50 %.1f ms, p99 %.1f ms",
						phase, p.Count, topic.AsString(), 1000*quantile(p, 0.5), 1000*quantile(p, 0.99))
				}
			case metricdata.Sum[int64]:
				for _, p := range data.DataPoints {
					if outcome, ok := p.Attributes.Value("outcome"); ok {
						t.Logf("%s: %d live readings %s", phase, p.Value, outcome.AsString())
					}
				}
			}
		}
	}
}

func quantile(p metricdata.ExponentialHistogramDataPoint[float64], q float64) float64 {
	rank, seen := uint64(math.Ceil(q*float64(p.Count))), p.ZeroCount
	for i, n := range p.PositiveBucket.Counts {
		if seen += n; seen >= rank {
			return math.Exp2(float64(int(p.PositiveBucket.Offset)+i+1) / math.Exp2(float64(p.Scale)))
		}
	}
	return 0
}

// 10,000 homes behind 100 concentrators, each home one reading a second. First with 1,000 device
// states a second in all beside them, then every home sends its evidence and its meter reading at once.
func TestLoadTenThousandHomes(t *testing.T) {
	f, reader := realFleet(t), meter()
	ctx, cancel := context.WithCancel(context.Background())
	ended := make(chan error, 1)
	go func() {
		ended <- run(ctx, config{brokers: brokers(), keys: "/keys", health: ":7420", devices: ":7421"}, quiet())
	}()
	eventually(t, 60*time.Second, "the gateway is healthy", func() bool { return health("7420") == http.StatusOK })

	var uplinks []*uplink
	for c := range 100 {
		uplinks = append(uplinks, connect(t, dial(t, "7421", clientTLS(t)), f, homeNames(1+100*c, 100+100*c)...))
	}
	// Signed before the clock starts: the homes would not share this machine's processors.
	burst := make([][]*gatewayv1.ConnectRequest, len(uplinks))
	var signing sync.WaitGroup
	for c, u := range uplinks {
		signing.Go(func() {
			for _, home := range u.homes {
				burst[c] = append(burst[c],
					f.evidence(home, fmt.Sprintf("load-e-%d-%s", started, home)), f.meter(home, fmt.Sprintf("load-m-%d-%s", started, home)))
			}
		})
	}
	signing.Wait()
	time.Sleep(time.Second)
	report(t, reader, "warm-up")

	stop, first := make(chan struct{}), time.Now()
	var readings sync.WaitGroup
	var late atomic.Int64 // how long this machine kept a loop that only sleeps from running
	readings.Go(func() {
		for {
			began := time.Now()
			select {
			case <-stop:
				return
			case <-time.After(10 * time.Millisecond):
			}
			late.Store(max(late.Load(), (time.Since(began) - 10*time.Millisecond).Milliseconds()))
		}
	})
	for _, u := range uplinks {
		readings.Go(func() {
			for n := int64(0); ; {
				select {
				case <-stop:
					return
				case <-time.After(5 * time.Millisecond):
				}
				// As many as are due, so that a machine that stalls does not quietly lower the rate.
				for due := time.Since(first).Milliseconds() / 10; n < due; n++ {
					home := u.homes[n%100]
					u.send <- reading(home, started*1000+n)
					if n%10 == 0 {
						u.keep(state(home, fmt.Sprintf("load-s-%d-%s-%d", started, home, n)))
					}
				}
			}
		})
	}
	time.Sleep(20 * time.Second)
	report(t, reader, "steady, 20 s")
	t.Logf("steady, 20 s: a loop that sleeps 10 ms woke up to %d ms late", late.Load())

	began := time.Now()
	for c, u := range uplinks {
		for _, frame := range burst[c] {
			u.remember(frame)
		}
		go func() {
			for _, frame := range burst[c] {
				u.send <- frame
			}
		}()
	}
	for _, u := range uplinks {
		eventually(t, time.Minute, "the burst is confirmed", func() bool { return u.waiting() < 5 }) // states keep coming
	}
	t.Logf("burst: 20,000 signed frames confirmed at the concentrators after %s", time.Since(began).Round(time.Millisecond))
	report(t, reader, "burst")
	close(stop)
	readings.Wait()
	for _, u := range uplinks {
		eventually(t, time.Minute, "everything is confirmed", func() bool { return u.waiting() == 0 })
	}
	checkNothingLost(t, uplinks...)
	cancel()
	if err := <-ended; err != nil {
		t.Error(err)
	}
}

// What it costs that every instance reads every order kept: seven days of six orders a day for 10,000 homes.
func TestLoadOrderHistory(t *testing.T) {
	const homes, each = 10_000, 42
	f, client := realFleet(t), kafkaClient(t, kgo.MaxBufferedRecords(1<<20))
	forgetOrders(t, client)
	defer forgetOrders(t, client) // the next test should not have to read them
	var signing sync.WaitGroup
	for _, home := range homeNames(1, homes) {
		signing.Go(func() {
			for version := range int64(each) {
				client.Produce(context.Background(),
					&kgo.Record{Topic: "dispatch.commands.v1", Key: []byte(home), Value: must(f.command(home, started, version+1, 0))}, nil)
			}
		})
	}
	signing.Wait()
	if err := client.Flush(context.Background()); err != nil {
		t.Fatal(err)
	}
	keys, err := loadKeys("/keys/public/keys.csv")
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	k, err := newKafka(ctx, brokers(), quiet())
	if err != nil {
		t.Fatal(err)
	}
	defer k.close()
	g := newGateway(keys, k, testMetrics(t), quiet())
	var records, bytes atomic.Int64
	began := time.Now()
	k.follow(ctx, func(r *kgo.Record) {
		records.Add(1)
		bytes.Add(int64(len(r.Value)))
		g.consume(r, false)
	}, cancel)
	t.Logf("%d orders, %d MB, read and verified in %s; the newest of %d homes kept",
		records.Load(), bytes.Load()/1_000_000, time.Since(began).Round(10*time.Millisecond), g.board.homesWithOrders())
}

func forgetOrders(t *testing.T, client *kgo.Client) {
	t.Helper()
	admin := kadm.NewClient(client)
	ends, err := admin.ListEndOffsets(context.Background(), "dispatch.commands.v1")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := admin.DeleteRecords(context.Background(), ends.Offsets()); err != nil {
		t.Fatal(err)
	}
}
