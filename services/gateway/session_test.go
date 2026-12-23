package main

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"strings"
	"sync"
	"testing"
	"testing/synctest"
	"time"

	"github.com/twmb/franz-go/pkg/kgo"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"

	commonv1 "github.com/vpetreski/ballast/contracts/gen/go/ballast/common/v1"
	gatewayv1 "github.com/vpetreski/ballast/contracts/gen/go/ballast/gateway/v1"
)

// fakeKafka answers only when the test says so, or at once when open.
type fakeKafka struct {
	mu      sync.Mutex
	open    bool
	waiting []waitingRecord
	records []*kgo.Record
	ids     *sync.Map // message ids of everything stored, when a test shares one Kafka between gateways
}

type waitingRecord struct {
	record *kgo.Record
	done   func(error)
}

func (k *fakeKafka) keep(r *kgo.Record, done func(error)) {
	k.mu.Lock()
	if !k.open {
		defer k.mu.Unlock()
		k.waiting = append(k.waiting, waitingRecord{r, done})
		return
	}
	k.store(r)
	k.mu.Unlock()
	done(nil)
}

func (k *fakeKafka) store(r *kgo.Record) {
	k.records = append(k.records, r)
	if k.ids != nil {
		k.ids.Store(recordID(r), true)
	}
}

func (k *fakeKafka) offer(r *kgo.Record, done func(error)) { k.keep(r, done) }

// answer settles the first n waiting records and says how many there were.
func (k *fakeKafka) answer(n int, err error) int {
	k.mu.Lock()
	n = min(n, len(k.waiting))
	batch := k.waiting[:n]
	k.waiting = k.waiting[n:]
	if err == nil {
		for _, w := range batch {
			k.store(w.record)
		}
	}
	k.mu.Unlock()
	for _, w := range batch {
		w.done(err)
	}
	return n
}

// stop fails whatever is still waiting, as closing the real client does.
func (k *fakeKafka) stop() {
	for k.answer(1<<30, errors.New("closed")) > 0 {
		synctest.Wait()
	}
}

func (k *fakeKafka) pending() int {
	k.mu.Lock()
	defer k.mu.Unlock()
	return len(k.waiting)
}

func (k *fakeKafka) stored() []*kgo.Record {
	k.mu.Lock()
	defer k.mu.Unlock()
	return append([]*kgo.Record(nil), k.records...)
}

// wire is a stream without gRPC. down runs on the gateway's sending goroutine.
type wire struct {
	ctx    context.Context //nolint:containedctx // it plays grpc.ServerStream
	cancel context.CancelFunc
	up     chan *gatewayv1.ConnectRequest
	down   func(*gatewayv1.ConnectResponse)
	ended  chan error
}

func (w *wire) Context() context.Context { return w.ctx }

func (w *wire) Recv() (*gatewayv1.ConnectRequest, error) {
	select {
	case f, ok := <-w.up:
		if !ok {
			return nil, io.EOF
		}
		return f, nil
	case <-w.ctx.Done():
		return nil, w.ctx.Err()
	}
}

func (w *wire) Send(f *gatewayv1.ConnectResponse) error {
	w.down(f)
	return w.ctx.Err()
}

// plug opens a stream. up is wide enough for the test never to wait; what the gateway has not taken stays in it.
func plug(g *gateway, down func(*gatewayv1.ConnectResponse), frames ...*gatewayv1.ConnectRequest) *wire {
	ctx, cancel := context.WithCancel(context.Background())
	w := &wire{ctx: ctx, cancel: cancel, up: make(chan *gatewayv1.ConnectRequest, 100_000), down: down, ended: make(chan error, 1)}
	for _, f := range frames {
		w.up <- f
	}
	go func() {
		err := g.serve(w)
		cancel() // as gRPC does when the handler returns
		w.ended <- err
	}()
	return w
}

func testGateway(t testing.TB, k *fakeKafka, homes ...string) *gateway {
	t.Helper()
	t.Cleanup(k.stop)
	return newGateway(testFleet.keyring(homes...), k, testMetrics(t), quiet())
}

func TestLiveReadingsNeverMakeTheStreamWait(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		kafka := &fakeKafka{}
		g := testGateway(t, kafka, "home-1", "home-2")
		c := newConcentrator(g.keys, g.clock, "home-1", "home-2")
		w := plug(g, c.receive, hello(c.homes...))
		defer w.cancel()
		for n := range int64(10_000) {
			w.up <- reading("home-1", n)
			w.up <- reading("home-2", n)
		}
		synctest.Wait()
		if len(w.up) != 0 {
			t.Fatalf("%d readings still on the stream while Kafka is silent", len(w.up))
		}
		if got := kafka.pending(); got > 2 {
			t.Fatalf("%d readings in flight for 2 homes", got)
		}

		time.Sleep(1500 * time.Millisecond) // this round takes a second and a half
		for kafka.answer(10, nil) > 0 {
			synctest.Wait()
		}
		newest := map[string]bool{}
		for _, r := range kafka.stored() {
			newest[string(r.Key)] = bytes.Equal(r.Value, must(reading(string(r.Key), 9_999).GetReading()))
		}
		if !newest["home-1"] || !newest["home-2"] {
			t.Fatalf("the newest reading did not win: %v", newest)
		}
		// No more than the round took was asked while readings were shed; a later round without loss takes it back.
		w.up <- reading("home-1", 10_000)
		synctest.Wait()
		kafka.answer(10, nil)
		synctest.Wait()
		if len(c.slowDowns) < 2 || c.slowDowns[0] != 1600 || c.slowDowns[len(c.slowDowns)-1] != 0 {
			t.Fatalf("SlowDown said %v, want 1600 first and 0 last", c.slowDowns)
		}
	})
}

func TestEvidenceWaitsOnTheStreamWhileOrdersStillGoDown(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		const sent = 1000
		kafka := &fakeKafka{}
		g := testGateway(t, kafka, "home-1")
		c := newConcentrator(g.keys, g.clock, "home-1")
		w := plug(g, c.receive, hello("home-1"))
		defer w.cancel()
		for n := range sent {
			f := testFleet.evidence("home-1", fmt.Sprint("e", n))
			c.remember(f)
			w.up <- f
		}
		synctest.Wait()
		if kafka.pending() != evidenceWindow || len(w.up) != sent-evidenceWindow-1 { // one is in read's hand
			t.Fatalf("Kafka holds %d, the stream %d", kafka.pending(), len(w.up))
		}
		if c.waiting() != sent {
			t.Fatal("something was confirmed before Kafka answered")
		}
		g.board.publish(mustOrder(t, g, testFleet.command("home-1", 1, 1, 0)))
		synctest.Wait()
		if _, version := c.holds("home-1"); version != 1 {
			t.Fatal("a paused stream did not deliver an order")
		}
		for kafka.answer(10, nil) > 0 {
			synctest.Wait()
		}
		if c.waiting() != 0 || len(kafka.stored()) != sent {
			t.Fatalf("%d never confirmed, %d stored", c.waiting(), len(kafka.stored()))
		}
	})
}

// A concentrator that never reads again: its Send blocks for ever.
func TestADeadConcentratorSlowsNobodyElse(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		kafka := &fakeKafka{open: true}
		g := testGateway(t, kafka, "home-1", "home-2")
		var dead *wire
		dead = plug(g, func(*gatewayv1.ConnectResponse) { <-dead.ctx.Done() }, hello("home-1"))
		defer dead.cancel()
		for n := range 1000 {
			dead.up <- testFleet.evidence("home-1", fmt.Sprint("dead", n))
		}
		synctest.Wait()
		if taken := len(kafka.stored()); taken != evidenceWindow {
			t.Fatalf("the gateway took %d frames from a concentrator that hears nothing, want %d", taken, evidenceWindow)
		}

		c := newConcentrator(g.keys, g.clock, "home-2")
		w := plug(g, c.receive, hello("home-2"))
		defer w.cancel()
		for n := range int64(1000) {
			g.board.publish(mustOrder(t, g, testFleet.command("home-1", 1, n+1, 0)))
			g.board.publish(mustOrder(t, g, testFleet.command("home-2", 1, n+1, 0)))
			f := testFleet.evidence("home-2", fmt.Sprint("alive", n))
			c.remember(f)
			w.up <- f
		}
		synctest.Wait()
		if _, version := c.holds("home-2"); version != 1000 || c.waiting() != 0 {
			t.Fatalf("the healthy one holds order %d and waits for %d confirmations", version, c.waiting())
		}
	})
}

func TestWhatIsNotProvenIsNotKept(t *testing.T) {
	forged := testFleet.evidence("home-1", "forged")
	forged.GetEvidence().Payload = append(forged.GetEvidence().Payload, 0x50, 0x01) // still valid protobuf
	byAnother := testFleet.evidence("home-1", "by-another")
	byAnother.GetEvidence().DeviceId = "home-2"
	asEvidence := &gatewayv1.ConnectRequest{Frame: &gatewayv1.ConnectRequest_Evidence{Evidence: testFleet.meter("home-1", "meter").GetMeter()}}
	cases := map[rejection]*gatewayv1.ConnectRequest{
		badSignature:  forged,
		wrongSigner:   byAnother,
		unknownDevice: testFleet.evidence("home-9", "stranger"),
		notServed:     state("home-2", "not-in-hello"),
		noMessageID:   testFleet.evidence("home-1", ""),
		unknownFrame:  {},
	}
	frames := []*gatewayv1.ConnectRequest{hello("home-1"), asEvidence}
	for _, f := range cases {
		frames = append(frames, f)
	}
	synctest.Test(t, func(t *testing.T) {
		kafka := &fakeKafka{open: true}
		var lines bytes.Buffer
		g := newGateway(testFleet.keyring("home-1", "home-2"), kafka, testMetrics(t), slog.New(slog.NewTextHandler(&lines, nil)))
		c := newConcentrator(g.keys, g.clock, "home-1")
		w := plug(g, c.receive, frames...)
		w.up <- testFleet.evidence("home-1", "good") // the stream survives all of it
		synctest.Wait()
		if len(c.confirmed) != 1 || !c.confirmed["good"] || len(kafka.stored()) != 1 {
			t.Fatalf("confirmed %v, stored %d", c.confirmed, len(kafka.stored()))
		}
		w.cancel()
		synctest.Wait()

		// Each reason by itself: the first rejection of a stream is always logged.
		for reason, frame := range cases {
			lines.Reset()
			w := plug(g, c.receive, hello("home-1"), frame)
			synctest.Wait()
			if !bytes.Contains(lines.Bytes(), []byte("reason="+reason.Error())) {
				t.Errorf("no log line says %s: %s", reason, &lines)
			}
			w.cancel()
			synctest.Wait()
		}
	})
}

func TestAHostileConcentratorCannotFillTheLog(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		var lines bytes.Buffer
		g := testGateway(t, &fakeKafka{open: true}, "home-1")
		g.log = slog.New(slog.NewTextHandler(&lines, nil))
		long := strings.Repeat("x", 1<<19)
		again := hello("home-1", long)
		again.GetHello().ConcentratorId = long
		w := plug(g, func(*gatewayv1.ConnectResponse) {}, again)
		defer w.cancel()
		for range 100 {
			w.up <- again
		}
		synctest.Wait()
		if lines.Len() > 5000 || strings.Count(lines.String(), "concentrator connected") != 1 {
			t.Fatalf("101 hellos wrote %d bytes, %d of them connected", lines.Len(), strings.Count(lines.String(), "concentrator connected"))
		}
	})
}

func TestStoppingConfirmsWhatWasAcceptedAndAcceptsNothingMore(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		kafka := &fakeKafka{}
		g := testGateway(t, kafka, "home-1")
		c := newConcentrator(g.keys, g.clock, "home-1")
		w := plug(g, c.receive, hello("home-1"), testFleet.evidence("home-1", "before"))
		synctest.Wait()
		close(g.draining)
		synctest.Wait()
		w.up <- testFleet.evidence("home-1", "after")
		synctest.Wait()
		if len(w.ended) != 0 {
			t.Fatal("the stream ended with evidence in flight")
		}
		kafka.answer(1, nil)
		if err := <-w.ended; status.Code(err) != codes.Unavailable {
			t.Fatalf("ended with %v", err)
		}
		if !c.confirmed["before"] || c.confirmed["after"] {
			t.Fatalf("confirmed %v", c.confirmed)
		}
	})
}

func TestEvidenceKafkaRefusesClosesTheStream(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		kafka := &fakeKafka{}
		g := testGateway(t, kafka, "home-1")
		c := newConcentrator(g.keys, g.clock, "home-1")
		w := plug(g, c.receive, hello("home-1"), testFleet.evidence("home-1", "e"))
		synctest.Wait()
		kafka.answer(1, errors.New("no"))
		if err := <-w.ended; status.Code(err) != codes.Unavailable || len(c.confirmed) != 0 {
			t.Fatalf("ended with %v, confirmed %v", err, c.confirmed)
		}
	})
}

func TestAConcentratorThatFinishesGetsItsLastConfirmation(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		kafka := &fakeKafka{}
		g := testGateway(t, kafka, "home-1")
		c := newConcentrator(g.keys, g.clock, "home-1")
		w := plug(g, c.receive, hello("home-1"), testFleet.evidence("home-1", "last"))
		close(w.up)
		synctest.Wait()
		kafka.answer(1, nil)
		if err := <-w.ended; err != nil || !c.confirmed["last"] {
			t.Fatalf("ended with %v, confirmed %v", err, c.confirmed)
		}
	})
}

func mustOrder(t testing.TB, g *gateway, s *commonv1.Signed) *order {
	t.Helper()
	o, err := openOrder(g.keys, must(s))
	if err != nil {
		t.Fatal(err)
	}
	return o
}

// Arbitrary bytes from an authenticated but hostile concentrator.
func FuzzFrames(f *testing.F) {
	homes := []string{"home-1", "home-2"}
	for _, frame := range []*gatewayv1.ConnectRequest{
		hello(homes...), reading("home-1", 1), state("home-1", "s"), ack("home-2", "a"), testFleet.evidence("home-1", "e"), testFleet.meter("home-2", "m"),
		{Frame: &gatewayv1.ConnectRequest_Evidence{Evidence: testFleet.meter("home-1", "a meter's word as evidence").GetMeter()}},
	} {
		f.Add(must(hello("home-1")), must(frame))
	}
	keys := testFleet.keyring(homes...)
	m := testMetrics(f)
	f.Fuzz(func(t *testing.T, first, second []byte) {
		kafka := &fakeKafka{open: true}
		s := &session{
			gateway: newGateway(keys, kafka, m, quiet()), out: newOutbox(), live: newLive(),
			window: make(chan struct{}, evidenceWindow), refused: make(chan error, 1),
		}
		for _, raw := range [][]byte{first, second} {
			frame := &gatewayv1.ConnectRequest{}
			if proto.Unmarshal(raw, frame) != nil {
				return // gRPC ends the stream here
			}
			if err := s.handle(context.Background(), frame); err != nil {
				t.Fatal(err)
			}
		}
		for home := range s.live.waiting {
			if !s.homes[home] {
				t.Fatalf("buffered a reading of %q, which this stream does not serve", home)
			}
		}
		for _, r := range kafka.stored() {
			signed := &commonv1.Signed{}
			signer, isSigned := map[string]string{"device.evidence.v1": "device:", "meter.readings.v1": "meter:"}[r.Topic]
			if isSigned && (proto.Unmarshal(r.Value, signed) != nil || keys.verify(signed, signer+string(r.Key)) != nil) {
				t.Fatalf("kept a record on %s that %s%s did not sign", r.Topic, signer, r.Key)
			}
			if !isSigned && !s.homes[string(r.Key)] {
				t.Fatalf("kept %s of %q, which this stream does not serve", r.Topic, r.Key)
			}
		}
	})
}
