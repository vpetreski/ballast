package main

import (
	"sync"

	"google.golang.org/protobuf/proto"

	commonv1 "github.com/vpetreski/ballast/contracts/gen/go/ballast/common/v1"
	dispatchv1 "github.com/vpetreski/ballast/contracts/gen/go/ballast/dispatch/v1"
)

// order is one signed command, with the three numbers the gateway needs from inside it.
type order struct {
	signed                  *commonv1.Signed
	epoch, version, untilUS int64
}

func openOrder(keys keyring, raw []byte) (*order, error) {
	signed, inner := &commonv1.Signed{}, &dispatchv1.Command{}
	if proto.Unmarshal(raw, signed) != nil {
		return nil, unreadable
	}
	if err := keys.verify(signed, "dispatch"); err != nil {
		return nil, err
	}
	if proto.Unmarshal(signed.GetPayload(), inner) != nil {
		return nil, unreadable
	}
	if device := inner.GetDeviceId(); device != signed.GetDeviceId() || !keys.knows(device) {
		return nil, unknownDevice
	}
	return &order{signed, inner.GetEpoch(), inner.GetVersion(), inner.GetUntilUs()}, nil
}

func (o *order) olderThan(other *order) bool {
	return o.epoch < other.epoch || o.epoch == other.epoch && o.version < other.version
}

// expired is false while the scenario clock is unknown: the home checks for itself, the gateway only saves it the trouble.
func (o *order) expired(c *clock) bool {
	now, known := c.scenarioUS()
	return known && o.untilUS != 0 && o.untilUS <= now
}

// switchboard knows the newest order of every home and which stream serves that home. Both change under one lock, so
// an order that arrives while a home connects reaches it one way or the other. Nothing here waits for a concentrator.
type switchboard struct {
	mu      sync.Mutex
	newest  map[string]*order
	serving map[string]*outbox
}

func newSwitchboard() *switchboard {
	return &switchboard{newest: map[string]*order{}, serving: map[string]*outbox{}}
}

// publish keeps the order and hands it to the stream that serves its home, if there is one here. An order superseded by
// one already seen is dropped, even when the newer one has expired: an old order must never come back. The same order
// again passes, because dispatch repeats an order that was not acknowledged.
func (b *switchboard) publish(o *order) {
	b.mu.Lock()
	defer b.mu.Unlock()
	device := o.signed.GetDeviceId()
	if held := b.newest[device]; held != nil && o.olderThan(held) {
		return
	}
	b.newest[device] = o
	if out := b.serving[device]; out != nil {
		out.order(o)
	}
}

// attach makes out the stream of these homes and gives it what they may have missed. The latest Hello wins: the stream
// that served a home before may be dead without knowing it.
func (b *switchboard) attach(out *outbox, homes map[string]bool) {
	b.mu.Lock()
	defer b.mu.Unlock()
	for device := range homes {
		b.serving[device] = out
		if o := b.newest[device]; o != nil {
			out.order(o)
		}
	}
}

func (b *switchboard) homesWithOrders() int {
	b.mu.Lock()
	defer b.mu.Unlock()
	return len(b.newest)
}

func (b *switchboard) detach(out *outbox, homes map[string]bool) {
	b.mu.Lock()
	defer b.mu.Unlock()
	for device := range homes {
		if b.serving[device] == out {
			delete(b.serving, device)
		}
	}
}
