package main

import (
	"sync"
	"time"
)

// outbox is what waits to go down one stream. Those who fill it never wait, and it is bounded without dropping anything
// that matters: one order per home (a newer one replaces it), one confirmation per place in the stream's evidence
// window, one SlowDown. That is the bulkhead: a concentrator that does not read fills its own outbox and nothing else.
type outbox struct {
	mu      sync.Mutex
	orders  map[string]*order
	durable []confirmation
	slow    *time.Duration
	ready   chan struct{} // holds one token while something waits
}

// confirmation is evidence Kafka has and the concentrator does not know about yet.
type confirmation struct {
	messageID, topic string
	received         time.Time
}

func newOutbox() *outbox {
	return &outbox{orders: map[string]*order{}, ready: make(chan struct{}, 1)}
}

func (o *outbox) order(next *order) {
	o.mu.Lock()
	defer o.mu.Unlock()
	o.orders[next.signed.GetDeviceId()] = next
	wake(o.ready)
}

func (o *outbox) confirm(c confirmation) {
	o.mu.Lock()
	defer o.mu.Unlock()
	o.durable = append(o.durable, c)
	wake(o.ready)
}

func (o *outbox) slowDown(interval time.Duration) {
	o.mu.Lock()
	defer o.mu.Unlock()
	o.slow = &interval
	wake(o.ready)
}

func (o *outbox) take() (map[string]*order, []confirmation, *time.Duration) {
	o.mu.Lock()
	defer o.mu.Unlock()
	orders, durable, slow := o.orders, o.durable, o.slow
	o.orders, o.durable, o.slow = map[string]*order{}, nil, nil
	return orders, durable, slow
}
