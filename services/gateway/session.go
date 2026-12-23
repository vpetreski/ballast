package main

import (
	"context"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"sync"
	"sync/atomic"
	"time"

	"github.com/twmb/franz-go/pkg/kgo"
	"golang.org/x/sync/semaphore"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
	"google.golang.org/protobuf/proto"

	commonv1 "github.com/vpetreski/ballast/contracts/gen/go/ballast/common/v1"
	gatewayv1 "github.com/vpetreski/ballast/contracts/gen/go/ballast/gateway/v1"
)

const (
	evidenceWindow = 64       // evidence one stream may have between "received" and "Durable sent"
	evidenceBudget = 64 << 20 // bytes of evidence all streams together may have waiting for Kafka
	recordOverhead = 512      // charged per record on top of its bytes, for the client's own bookkeeping

	slowDownStep = 100 * time.Millisecond // SlowDown is rounded up to this
)

// bus is Kafka as a stream sees it. done is called exactly once, from any goroutine.
type bus interface {
	keep(r *kgo.Record, done func(error))  // evidence: done(nil) only after all replicas have it; waits for a broker for ever
	offer(r *kgo.Record, done func(error)) // live: gives up after a moment
}

// stream is the part of the gRPC stream the gateway uses.
type stream interface {
	Context() context.Context
	Recv() (*gatewayv1.ConnectRequest, error)
	Send(*gatewayv1.ConnectResponse) error
}

type gateway struct {
	gatewayv1.UnimplementedDeviceGatewayServiceServer
	keys     keyring
	bus      bus
	board    *switchboard
	clock    *clock
	metrics  *metrics
	log      *slog.Logger
	budget   *semaphore.Weighted
	draining chan struct{} // closed on SIGTERM
}

func newGateway(keys keyring, b bus, m *metrics, log *slog.Logger) *gateway {
	return &gateway{
		keys: keys, bus: b, board: newSwitchboard(), clock: &clock{}, metrics: m, log: log,
		budget: semaphore.NewWeighted(evidenceBudget), draining: make(chan struct{}),
	}
}

// session is one concentrator's stream. Three goroutines work for it and share only what has its own lock:
// read takes frames, write sends them, pump carries live readings to Kafka.
type session struct {
	*gateway
	out     *outbox
	live    *live
	window  chan struct{}   // one entry per evidence frame not yet confirmed to the concentrator
	refused chan error      // Kafka said no for good
	homes   map[string]bool // from the last Hello, nil before the first; only read touches it
	rejects int64           // only read touches it
}

func (g *gateway) Connect(st gatewayv1.DeviceGatewayService_ConnectServer) error { return g.serve(st) }

func (g *gateway) serve(st stream) error {
	ctx, cancel := context.WithCancel(st.Context())
	defer cancel()
	s := &session{
		gateway: g, out: newOutbox(), live: newLive(),
		window: make(chan struct{}, evidenceWindow), refused: make(chan error, 1),
	}
	g.metrics.streams.Add(ctx, 1)
	defer g.metrics.streams.Add(context.WithoutCancel(ctx), -1)

	ended := make(chan error, 2)
	go func() { ended <- s.read(ctx, st) }()
	go func() { ended <- s.write(ctx, st) }()
	go s.pump(ctx)

	select {
	case err := <-ended:
		if errors.Is(err, io.EOF) { // the concentrator has nothing more to say, but may still wait for a Durable
			return s.settle(ctx)
		}
		return err
	case err := <-s.refused:
		return s.closeRefused(err)
	case <-g.draining:
		if err := s.settle(ctx); err != nil {
			return err
		}
		return status.Error(codes.Unavailable, "gateway is stopping, connect again")
	}
}

// closeRefused ends the stream: only a new one makes the concentrator send its unconfirmed evidence again.
func (s *session) closeRefused(err error) error {
	s.log.Error("kafka refused evidence, closing the stream", "error", err)
	return status.Error(codes.Unavailable, "evidence could not be stored, connect again")
}

// settle takes every place in the window for itself. When it has them all, nothing accepted is unconfirmed and nothing
// more can be accepted.
func (s *session) settle(ctx context.Context) error {
	for range cap(s.window) {
		select {
		case s.window <- struct{}{}:
		case err := <-s.refused:
			return s.closeRefused(err)
		case <-ctx.Done():
			return ctx.Err()
		}
	}
	return nil
}

func (s *session) read(ctx context.Context, st stream) error {
	defer func() { s.board.detach(s.out, s.homes) }()
	for {
		frame, err := st.Recv()
		if err != nil {
			return err
		}
		if err := s.handle(ctx, frame); err != nil {
			return err
		}
	}
}

// handle is where the two promises part. A live reading never makes the stream wait; everything else may.
func (s *session) handle(ctx context.Context, frame *gatewayv1.ConnectRequest) error {
	received := wallNow()
	switch f := frame.GetFrame().(type) {
	case *gatewayv1.ConnectRequest_Hello:
		s.hello(f.Hello)
	case *gatewayv1.ConnectRequest_Reading:
		if !s.homes[f.Reading.GetDeviceId()] {
			s.reject(notServed, f.Reading.GetDeviceId())
			return nil
		}
		s.live.offer(f.Reading)
	case *gatewayv1.ConnectRequest_State:
		return s.keepUnsigned(ctx, "device.state.v1", f.State, received)
	case *gatewayv1.ConnectRequest_Ack:
		return s.keepUnsigned(ctx, "device.acks.v1", f.Ack, received)
	case *gatewayv1.ConnectRequest_Evidence:
		return s.keepSigned(ctx, "device.evidence.v1", "device:", f.Evidence, received)
	case *gatewayv1.ConnectRequest_Meter:
		return s.keepSigned(ctx, "meter.readings.v1", "meter:", f.Meter, received)
	default: // a newer concentrator may know frames this gateway does not
		s.reject(unknownFrame, "")
	}
	return nil
}

// hello replaces the list of homes, so a concentrator can say it again when a home comes back.
func (s *session) hello(h *gatewayv1.Hello) {
	homes := make(map[string]bool, len(h.GetDeviceIds()))
	for _, device := range h.GetDeviceIds() {
		if !s.keys.knows(device) {
			s.reject(unknownDevice, device)
			continue
		}
		homes[device] = true
	}
	if s.homes == nil { // once per stream
		s.log.Info("concentrator connected", "concentrator", short(h.GetConcentratorId()), "homes", len(homes))
	}
	s.board.detach(s.out, s.homes)
	s.homes = homes
	s.board.attach(s.out, homes)
}

// message is what every frame of a home has in common.
type message interface {
	proto.Message
	GetMeta() *commonv1.Meta
	GetDeviceId() string
}

// keepSigned needs no Hello: the signature says whose it is. The home may have moved on since.
func (s *session) keepSigned(ctx context.Context, topic, signer string, m *commonv1.Signed, received time.Time) error {
	if err := s.keys.verify(m, signer+m.GetDeviceId()); err != nil {
		s.reject(err, m.GetDeviceId())
		return nil
	}
	return s.keep(ctx, topic, m, received)
}

func (s *session) keepUnsigned(ctx context.Context, topic string, m message, received time.Time) error {
	if !s.homes[m.GetDeviceId()] {
		s.reject(notServed, m.GetDeviceId())
		return nil
	}
	return s.keep(ctx, topic, m, received)
}

// keep waits for a place in the window and in the budget. While it waits nobody reads the stream, HTTP/2 stops granting
// the concentrator room to send, and the evidence stays where it is safe: in the home.
func (s *session) keep(ctx context.Context, topic string, m message, received time.Time) error {
	id := m.GetMeta().GetMessageId()
	if id == "" {
		s.reject(noMessageID, m.GetDeviceId())
		return nil
	}
	r := record(topic, m)
	size := int64(len(r.Value) + recordOverhead)
	select {
	case s.window <- struct{}{}:
	case <-ctx.Done():
		return ctx.Err()
	}
	if err := s.budget.Acquire(ctx, size); err != nil {
		return err
	}
	s.bus.keep(r, func(err error) {
		s.budget.Release(size)
		if err != nil {
			select {
			case s.refused <- err:
			default:
			}
			return
		}
		s.out.confirm(confirmation{id, topic, received})
	})
	return nil
}

// short is for names a stranger chose. A hostile concentrator must not be able to fill our log.
func short(name string) string { return fmt.Sprintf("%.64s", name) }

// reject logs the 1st, 2nd, 4th, 8th... of a stream, for the same reason.
func (s *session) reject(why error, device string) {
	s.metrics.rejected(why)
	if s.rejects++; s.rejects&(s.rejects-1) == 0 {
		s.log.Warn("frame rejected", "reason", why.Error(), "device", short(device), "rejected_on_this_stream", s.rejects)
	}
}

// write is the only sender. A slow concentrator makes it wait here, alone.
func (s *session) write(ctx context.Context, st stream) error {
	for {
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-s.out.ready:
		}
		orders, durable, slow := s.out.take()
		for _, o := range orders {
			if o.expired(s.clock) {
				continue
			}
			if err := st.Send(&gatewayv1.ConnectResponse{Frame: &gatewayv1.ConnectResponse_Command{Command: o.signed}}); err != nil {
				return err
			}
			s.metrics.orders.Add(ctx, 1)
		}
		if len(durable) > 0 {
			ids := make([]string, len(durable))
			for i, c := range durable {
				ids[i] = c.messageID
			}
			if err := st.Send(&gatewayv1.ConnectResponse{Frame: &gatewayv1.ConnectResponse_Durable{Durable: &gatewayv1.Durable{MessageIds: ids}}}); err != nil {
				return err
			}
			for _, c := range durable {
				<-s.window
				s.metrics.kept(c.topic, wallNow().Sub(c.received))
			}
		}
		if slow != nil {
			ms := int32(slow.Milliseconds()) //nolint:gosec // seconds, never near the limit
			if err := st.Send(&gatewayv1.ConnectResponse{Frame: &gatewayv1.ConnectResponse_SlowDown{SlowDown: &gatewayv1.SlowDown{MinIntervalMs: ms}}}); err != nil {
				return err
			}
		}
	}
}

// pump carries live readings in rounds: take what waits, send it, wait for the answers, repeat. While a round runs, newer
// readings replace older ones, so a slow Kafka costs readings and not memory. A round that lost readings asks the
// concentrator to send no more often than a round lasts; a round that lost none takes that back with 0.
func (s *session) pump(ctx context.Context) {
	var asked time.Duration
	for {
		select {
		case <-ctx.Done():
			return
		case <-s.live.ready:
		}
		began := wallNow()
		batch, shed := s.live.take()
		var round sync.WaitGroup
		var failed atomic.Int64
		round.Add(len(batch))
		for _, r := range batch {
			s.bus.offer(record("telemetry.readings.v1", r), func(err error) {
				if err != nil {
					failed.Add(1)
				}
				round.Done()
			})
		}
		round.Wait()
		lost := shed + failed.Load()
		s.metrics.live(int64(len(batch))-failed.Load(), lost)
		var ask time.Duration
		if lost > 0 {
			ask = wallNow().Sub(began).Truncate(slowDownStep) + slowDownStep
		}
		if ask != asked {
			s.out.slowDown(ask)
			asked = ask
		}
	}
}

func record(topic string, m message) *kgo.Record {
	value, err := proto.Marshal(m)
	if err != nil {
		panic(err) // it was unmarshalled from the wire a moment ago
	}
	return &kgo.Record{Topic: topic, Key: []byte(m.GetDeviceId()), Value: value}
}
