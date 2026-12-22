package main

import (
	"sync"

	devicev1 "github.com/vpetreski/ballast/contracts/gen/go/ballast/device/v1"
)

// live is where readings wait for Kafka: one place per home. A newer reading takes the place of an older one, so the
// buffer cannot grow past the number of homes and whoever fills it never waits.
type live struct {
	mu      sync.Mutex
	waiting map[string]*devicev1.Reading
	shed    int64
	ready   chan struct{} // holds one token while something waits
}

func newLive() *live {
	return &live{waiting: map[string]*devicev1.Reading{}, ready: make(chan struct{}, 1)}
}

func (l *live) offer(r *devicev1.Reading) {
	l.mu.Lock()
	defer l.mu.Unlock()
	old, taken := l.waiting[r.GetDeviceId()]
	if taken {
		l.shed++ // one of the two is lost, whichever is older
	}
	if !taken || r.GetSequence() > old.GetSequence() {
		l.waiting[r.GetDeviceId()] = r
	}
	wake(l.ready)
}

// take empties the buffer and says how many readings were shed since the last time.
func (l *live) take() (map[string]*devicev1.Reading, int64) {
	l.mu.Lock()
	defer l.mu.Unlock()
	batch, shed := l.waiting, l.shed
	l.waiting, l.shed = make(map[string]*devicev1.Reading, len(batch)), 0
	return batch, shed
}

// wake leaves a token without ever waiting. One token is enough: the reader takes everything there is.
func wake(ready chan<- struct{}) {
	select {
	case ready <- struct{}{}:
	default:
	}
}
