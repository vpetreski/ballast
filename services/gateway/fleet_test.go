package main

import (
	"crypto/ed25519"
	"crypto/sha256"
	"fmt"
	"io"
	"log/slog"
	"sync"
	"testing"

	"github.com/twmb/franz-go/pkg/kgo"
	"google.golang.org/protobuf/proto"

	commonv1 "github.com/vpetreski/ballast/contracts/gen/go/ballast/common/v1"
	devicev1 "github.com/vpetreski/ballast/contracts/gen/go/ballast/device/v1"
	dispatchv1 "github.com/vpetreski/ballast/contracts/gen/go/ballast/dispatch/v1"
	gatewayv1 "github.com/vpetreski/ballast/contracts/gen/go/ballast/gateway/v1"
)

// fleet can sign for every home and for dispatch, with the keys infra/identity/provision.py derives.
type fleet struct {
	seed     string
	dispatch ed25519.PrivateKey
}

var testFleet = fleet{seed: "test", dispatch: fleet{seed: "test"}.key("dispatch")}

var madeKeys sync.Map // deriving a key is slow under the race detector

func (f fleet) key(id string) ed25519.PrivateKey {
	seed := sha256.Sum256([]byte(f.seed + "|" + id))
	if key, made := madeKeys.Load(seed); made {
		return key.(ed25519.PrivateKey)
	}
	key := ed25519.NewKeyFromSeed(seed[:])
	madeKeys.Store(seed, key)
	return key
}

func (f fleet) keyring(homes ...string) keyring {
	keys := keyring{"dispatch": f.dispatch.Public().(ed25519.PublicKey)}
	for _, h := range homes {
		for _, id := range []string{"device:" + h, "meter:" + h} {
			keys[id] = f.key(id).Public().(ed25519.PublicKey)
		}
	}
	return keys
}

func must(m proto.Message) []byte {
	raw, err := proto.Marshal(m)
	if err != nil {
		panic(err)
	}
	return raw
}

func meta(id string) *commonv1.Meta { return &commonv1.Meta{MessageId: id, Producer: "edge"} }

func (f fleet) sign(key ed25519.PrivateKey, keyID, home, id string, inner proto.Message) *commonv1.Signed {
	payload := must(inner)
	return &commonv1.Signed{Meta: meta(id), DeviceId: home, KeyId: keyID, Payload: payload, Signature: ed25519.Sign(key, payload)}
}

func (f fleet) evidence(home, id string) *gatewayv1.ConnectRequest {
	e := &devicev1.Evidence{Meta: meta(id), DeviceId: home, AwardId: "award-1", Epoch: 1, Version: 1, ToUs: 150_000_000}
	for i := range int64(150) { // what edge sends for one trip: a sample per second
		e.Samples = append(e.Samples, &devicev1.EvidenceSample{AtUs: i * 1_000_000, FrequencyUhz: 49_500_000 + i, PowerW: 4000})
	}
	return &gatewayv1.ConnectRequest{Frame: &gatewayv1.ConnectRequest_Evidence{
		Evidence: f.sign(f.key("device:"+home), "device:"+home, home, id, e),
	}}
}

func (f fleet) meter(home, id string) *gatewayv1.ConnectRequest {
	m := &devicev1.MeterReading{Meta: meta(id), DeviceId: home, MeterId: "meter-" + home, ExportedJ: 1}
	return &gatewayv1.ConnectRequest{Frame: &gatewayv1.ConnectRequest_Meter{
		Meter: f.sign(f.key("meter:"+home), "meter:"+home, home, id, m),
	}}
}

func (f fleet) command(home string, epoch, version, untilUS int64) *commonv1.Signed {
	id := fmt.Sprintf("command-%s-%d-%d", home, epoch, version)
	return f.sign(f.dispatch, "dispatch", home, id, &dispatchv1.Command{
		Meta: meta(id), DeviceId: home, AwardId: "award-1", Kind: dispatchv1.CommandKind_COMMAND_KIND_ARM, Epoch: epoch, Version: version, UntilUs: untilUS,
		Curve: &dispatchv1.DroopCurve{NominalUhz: 50_000_000, DeadbandUhz: 15_000, FullAtUhz: 500_000, PowerLimitW: 4000},
	})
}

func reading(home string, sequence int64) *gatewayv1.ConnectRequest {
	return &gatewayv1.ConnectRequest{Frame: &gatewayv1.ConnectRequest_Reading{Reading: &devicev1.Reading{
		Meta: meta(fmt.Sprintf("reading-%s-%d", home, sequence)), DeviceId: home, DistrictId: "district-01", Sequence: sequence, FrequencyUhz: 50_000_000,
	}}}
}

func state(home, id string) *gatewayv1.ConnectRequest {
	return &gatewayv1.ConnectRequest{Frame: &gatewayv1.ConnectRequest_State{State: &devicev1.DeviceState{Meta: meta(id), DeviceId: home}}}
}

func ack(home, id string) *gatewayv1.ConnectRequest {
	return &gatewayv1.ConnectRequest{Frame: &gatewayv1.ConnectRequest_Ack{Ack: &devicev1.CommandAck{Meta: meta(id), DeviceId: home}}}
}

func hello(homes ...string) *gatewayv1.ConnectRequest {
	return &gatewayv1.ConnectRequest{Frame: &gatewayv1.ConnectRequest_Hello{Hello: &gatewayv1.Hello{ConcentratorId: "c-test", DeviceIds: homes}}}
}

// messageID of an evidence-path frame.
func messageID(frame *gatewayv1.ConnectRequest) string {
	switch f := frame.GetFrame().(type) {
	case *gatewayv1.ConnectRequest_Evidence:
		return f.Evidence.GetMeta().GetMessageId()
	case *gatewayv1.ConnectRequest_Meter:
		return f.Meter.GetMeta().GetMessageId()
	case *gatewayv1.ConnectRequest_State:
		return f.State.GetMeta().GetMessageId()
	case *gatewayv1.ConnectRequest_Ack:
		return f.Ack.GetMeta().GetMessageId()
	}
	return ""
}

// concentrator is the part of a real one that survives a lost connection: unconfirmed evidence, and the order each home
// holds. It obeys an order as the contract says: signed by dispatch, not expired, newer than any before.
type concentrator struct {
	mu          sync.Mutex
	homes       []string
	keys        keyring
	clock       *clock
	unconfirmed map[string]*gatewayv1.ConnectRequest
	queue       []string // ids in the order they were made
	held        map[string]*order
	confirmed   map[string]bool
	slowDowns   []int32
	faults      []string // things a gateway must never do
}

func newConcentrator(keys keyring, c *clock, homes ...string) *concentrator {
	return &concentrator{
		homes: homes, keys: keys, clock: c, unconfirmed: map[string]*gatewayv1.ConnectRequest{},
		held: map[string]*order{}, confirmed: map[string]bool{},
	}
}

func (c *concentrator) remember(frame *gatewayv1.ConnectRequest) {
	c.mu.Lock()
	defer c.mu.Unlock()
	id := messageID(frame)
	c.unconfirmed[id] = frame
	c.queue = append(c.queue, id)
}

// resend is what goes up after every new Hello.
func (c *concentrator) resend() []*gatewayv1.ConnectRequest {
	c.mu.Lock()
	defer c.mu.Unlock()
	var frames []*gatewayv1.ConnectRequest
	for _, id := range c.queue {
		if f := c.unconfirmed[id]; f != nil {
			frames = append(frames, f)
		}
	}
	return frames
}

func (c *concentrator) fault(what string) {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.faults = append(c.faults, what)
}

func (c *concentrator) receive(frame *gatewayv1.ConnectResponse) {
	c.mu.Lock()
	defer c.mu.Unlock()
	switch f := frame.GetFrame().(type) {
	case *gatewayv1.ConnectResponse_Command:
		if !ed25519.Verify(c.keys["dispatch"], f.Command.GetPayload(), f.Command.GetSignature()) {
			c.faults = append(c.faults, "sent a forged order")
			return
		}
		o, err := openOrder(c.keys, must(f.Command))
		if err != nil {
			c.faults = append(c.faults, "sent an order that is "+err.Error())
			return
		}
		home := f.Command.GetDeviceId()
		if o.expired(c.clock) {
			c.faults = append(c.faults, "sent an expired order")
		} else if held := c.held[home]; held == nil || held.olderThan(o) {
			c.held[home] = o
		}
	case *gatewayv1.ConnectResponse_Durable:
		for _, id := range f.Durable.GetMessageIds() {
			delete(c.unconfirmed, id)
			c.confirmed[id] = true
		}
	case *gatewayv1.ConnectResponse_SlowDown:
		c.slowDowns = append(c.slowDowns, f.SlowDown.GetMinIntervalMs())
	}
}

func (c *concentrator) waiting() int {
	c.mu.Lock()
	defer c.mu.Unlock()
	return len(c.unconfirmed)
}

func (c *concentrator) confirmations() int {
	c.mu.Lock()
	defer c.mu.Unlock()
	return len(c.confirmed)
}

func (c *concentrator) holds(home string) (epoch, version int64) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if o := c.held[home]; o != nil {
		return o.epoch, o.version
	}
	return 0, 0
}

func homeNames(from, to int) []string {
	names := make([]string, 0, to-from+1)
	for n := from; n <= to; n++ {
		names = append(names, fmt.Sprintf("home-%05d", n))
	}
	return names
}

func quiet() *slog.Logger { return slog.New(slog.NewJSONHandler(io.Discard, nil)) }

func testMetrics(t testing.TB) *metrics {
	t.Helper()
	m, err := newMetrics()
	if err != nil {
		t.Fatal(err)
	}
	return m
}

// recordID is the message id inside a record of the evidence path.
func recordID(r *kgo.Record) string {
	var m message = &commonv1.Signed{}
	switch r.Topic {
	case "telemetry.readings.v1":
		return ""
	case "device.state.v1":
		m = &devicev1.DeviceState{}
	case "device.acks.v1":
		m = &devicev1.CommandAck{}
	}
	if err := proto.Unmarshal(r.Value, m); err != nil {
		return "unreadable"
	}
	return m.GetMeta().GetMessageId()
}
