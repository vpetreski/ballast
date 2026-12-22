package main

import (
	"sync/atomic"
	"time"

	simv1 "github.com/vpetreski/ballast/contracts/gen/go/ballast/sim/v1"
)

// wallNow is the only place that reads the machine's clock; the linter refuses time.Now everywhere else.
func wallNow() time.Time { return time.Now() } //nolint:forbidigo // the one adapter

// clock turns the wall clock into scenario time.
type clock struct {
	anchor atomic.Pointer[simv1.ClockAnchor]
}

func (c *clock) set(a *simv1.ClockAnchor) {
	if held := c.anchor.Load(); held == nil || a.GetRevision() >= held.GetRevision() {
		c.anchor.Store(a)
	}
}

// scenarioUS is false until the edge has published a clock.
func (c *clock) scenarioUS() (int64, bool) {
	a := c.anchor.Load()
	if a == nil {
		return 0, false
	}
	passed := wallNow().Sub(a.GetAnchorWall().AsTime()).Microseconds()
	return a.GetAnchorScenarioUs() + passed*a.GetSpeedMilli()/1000, true
}
