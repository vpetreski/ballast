package main

import (
	"fmt"
	"slices"
	"sync"
	"testing"
	"testing/synctest"
	"time"

	"google.golang.org/protobuf/types/known/timestamppb"
	"pgregory.net/rapid"

	"github.com/twmb/franz-go/pkg/kgo"

	gatewayv1 "github.com/vpetreski/ballast/contracts/gen/go/ballast/gateway/v1"
	simv1 "github.com/vpetreski/ballast/contracts/gen/go/ballast/sim/v1"
)

func anchorRecord(revision, scenarioUS, speedMilli int64) *kgo.Record {
	return &kgo.Record{Topic: "sim.clock.v1", Value: must(&simv1.ClockAnchor{
		AnchorWall: timestamppb.New(time.Now()), AnchorScenarioUs: scenarioUS, SpeedMilli: speedMilli, Revision: revision,
	})}
}

func TestScenarioTime(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		g := testGateway(t, &fakeKafka{})
		if _, known := g.clock.scenarioUS(); known {
			t.Fatal("knows the time before edge said it")
		}
		g.consume(anchorRecord(2, 1_000_000, 2000), false)
		g.consume(anchorRecord(1, 9_000_000, 1000), false) // older: ignored
		time.Sleep(3 * time.Second)
		if now, _ := g.clock.scenarioUS(); now != 7_000_000 {
			t.Fatalf("scenario time %d, want 7000000", now)
		}
	})
}

// A concentrator reconnects before the gateway notices that the old stream is dead. The end of the old one must not
// disconnect the homes.
func TestALateGoodbyeDoesNotCutTheNewStream(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		g := testGateway(t, &fakeKafka{}, "home-1")
		c := newConcentrator(g.keys, g.clock, "home-1")
		old := plug(g, func(*gatewayv1.ConnectResponse) {}, hello("home-1"))
		synctest.Wait()
		w := plug(g, c.receive, hello("home-1"))
		defer w.cancel()
		synctest.Wait()
		old.cancel()
		synctest.Wait()
		g.board.publish(mustOrder(t, g, testFleet.command("home-1", 1, 1, 0)))
		synctest.Wait()
		if _, version := c.holds("home-1"); version != 1 {
			t.Fatal("the order did not reach the new stream")
		}
	})
}

// world is one Kafka, two gateway instances and two concentrators with two homes each, driven by rapid one step at a
// time. testing/synctest gives it a fake clock, and synctest.Wait returns when no goroutine has anything left to do.
type world struct {
	t             testing.TB
	keys          keyring
	orders        []*kgo.Record // dispatch.commands.v1 since the beginning
	newest        map[string]*order
	made          []string // every evidence id
	stored        *sync.Map
	instances     [2]*instance
	concentrators [2]*concentrator
	links         []*link
	latest        [2]*link // the last one each concentrator opened, cut or not
	sequence      int64
}

type instance struct {
	*gateway
	kafka *fakeKafka
	read  int // how much of orders it has seen
}

type link struct {
	*wire
	concentrator, instance int
}

func newWorld(t testing.TB) *world {
	homes := homeNames(1, 4)
	w := &world{t: t, keys: testFleet.keyring(homes...), newest: map[string]*order{}, stored: &sync.Map{}}
	w.orders = []*kgo.Record{anchorRecord(1, 0, 1000)}
	for i := range w.instances {
		w.start(i)
	}
	for i := range w.concentrators {
		w.concentrators[i] = newConcentrator(w.keys, w.instances[0].clock, homes[2*i:2*i+2]...)
	}
	return w
}

// start does what run does: first the whole history, then the door opens.
func (w *world) start(i int) {
	k := &fakeKafka{ids: w.stored}
	w.instances[i] = &instance{gateway: newGateway(w.keys, k, testMetrics(w.t), quiet()), kafka: k}
	w.catchUp(i, len(w.orders))
}

func (w *world) catchUp(i, records int) {
	in := w.instances[i]
	for ; records > 0 && in.read < len(w.orders); records-- {
		in.consume(w.orders[in.read], true)
		in.read++
	}
}

// connect opens a new stream and leaves an earlier one alone: the gateway cannot know that it is dead.
func (w *world) connect(c, i int) {
	con := w.concentrators[c]
	down := func(f *gatewayv1.ConnectResponse) {
		for _, id := range f.GetDurable().GetMessageIds() {
			if _, there := w.stored.Load(id); !there {
				con.fault("confirmed " + id + " before Kafka had it")
			}
		}
		con.receive(f)
	}
	frames := append([]*gatewayv1.ConnectRequest{hello(con.homes...)}, con.resend()...)
	w.latest[c] = &link{plug(w.instances[i].gateway, down, frames...), c, i}
	w.links = append(w.links, w.latest[c])
}

func (w *world) cut(which func(*link) bool) {
	w.links = slices.DeleteFunc(w.links, func(l *link) bool {
		if which(l) {
			l.cancel()
			return true
		}
		return false
	})
}

func (w *world) send(c int, f *gatewayv1.ConnectRequest) {
	if l := w.latest[c]; l != nil {
		l.up <- f // into the void if it was cut
	}
}

func (w *world) stop() {
	w.cut(func(*link) bool { return true })
	synctest.Wait()
	for _, in := range w.instances {
		in.kafka.stop()
	}
}

// check runs after every step: nothing forbidden was sent, and a home that is online holds what its gateway knows.
func (w *world) check(t *rapid.T) {
	synctest.Wait()
	for i, c := range w.concentrators {
		c.mu.Lock()
		faults := slices.Clone(c.faults)
		c.mu.Unlock()
		if len(faults) > 0 {
			t.Fatal(faults)
		}
		if l := w.latest[i]; slices.Contains(w.links, l) {
			for _, home := range c.homes {
				w.checkOrder(t, c, home, w.instances[l.instance].board.newest[home])
			}
		}
	}
}

func (w *world) checkOrder(t *rapid.T, c *concentrator, home string, newest *order) {
	if newest == nil || newest.expired(c.clock) {
		return
	}
	if held := c.held[home]; held == nil || held.olderThan(newest) {
		epoch, version := c.holds(home)
		t.Fatalf("%s is online and holds order %d/%d, the newest is %d/%d", home, epoch, version, newest.epoch, newest.version)
	}
}

// settle lets the world come to rest: every home online, every order read, Kafka answering.
func (w *world) settle() {
	for i := range w.instances {
		w.catchUp(i, len(w.orders))
	}
	w.cut(func(*link) bool { return true })
	synctest.Wait()
	for c := range w.concentrators {
		w.connect(c, c)
	}
	for again := true; again; {
		again = false
		synctest.Wait()
		for _, in := range w.instances {
			again = in.kafka.answer(1000, nil) > 0 || again
		}
	}
}

func (w *world) checkAtRest(t *rapid.T) {
	for _, id := range w.made {
		if _, there := w.stored.Load(id); !there {
			t.Fatalf("evidence %s is lost", id)
		}
	}
	for _, c := range w.concentrators {
		if n := c.waiting(); n > 0 {
			t.Fatalf("%d frames were never confirmed", n)
		}
		for _, home := range c.homes {
			w.checkOrder(t, c, home, w.newest[home])
		}
	}
}

// Whatever the interleaving of connections, cuts, restarts, lag, late answers and forged or repeated orders: a home ends
// with its newest order unless that has expired, no evidence is lost, and nothing is confirmed before Kafka has it.
func TestNothingIsLostWhateverHappens(t *testing.T) {
	synctest.Test(t, func(t *testing.T) {
		// Hidden behind the interface, because rapid would ask a *testing.T for its deadline and synctest forbids that.
		rapid.Check(struct{ testing.TB }{t}, func(rt *rapid.T) {
			w := newWorld(t)
			defer w.stop()
			pick := func(t *rapid.T, what string, n int) int { return rapid.IntRange(0, n-1).Draw(t, what) }
			home := rapid.SampledFrom(homeNames(1, 4))

			rt.Repeat(map[string]func(*rapid.T){
				"connect": func(t *rapid.T) { w.connect(pick(t, "concentrator", 2), pick(t, "instance", 2)) },
				"cut": func(t *rapid.T) { // any stream, also an old one that the gateway still believes in
					if len(w.links) == 0 {
						t.Skip()
					}
					victim := w.links[pick(t, "link", len(w.links))]
					w.cut(func(l *link) bool { return l == victim })
				},
				"evidence": func(t *rapid.T) {
					c := pick(t, "concentrator", 2)
					for range rapid.SampledFrom([]int{1, 3, evidenceWindow + 10}).Draw(t, "burst") {
						id := fmt.Sprint("evidence-", len(w.made))
						f := testFleet.meter(w.concentrators[c].homes[pick(t, "home", 2)], id)
						w.made = append(w.made, id)
						w.concentrators[c].remember(f)
						w.send(c, f)
					}
				},
				"reading": func(t *rapid.T) {
					w.sequence++
					c := pick(t, "concentrator", 2)
					w.send(c, reading(w.concentrators[c].homes[0], w.sequence))
				},
				"kafka answers": func(t *rapid.T) {
					w.instances[pick(t, "instance", 2)].kafka.answer(rapid.IntRange(1, 100).Draw(t, "records"), nil)
				},
				"dispatch orders": func(t *rapid.T) { // any epoch and version: late, repeated, superseded
					until := int64(0)
					if now, _ := w.instances[0].clock.scenarioUS(); rapid.Bool().Draw(t, "ends") {
						until = now + rapid.Int64Range(1, 100_000_000).Draw(t, "until")
					}
					device := home.Draw(t, "home")
					s := testFleet.command(device, rapid.Int64Range(1, 3).Draw(t, "epoch"), rapid.Int64Range(1, 5).Draw(t, "version"), until)
					o := mustOrder(w.t, w.instances[0].gateway, s)
					if held := w.newest[device]; held != nil && !held.olderThan(o) && !o.olderThan(held) {
						s = held.signed // dispatch never reuses a version for something else
					} else if held == nil || held.olderThan(o) {
						w.newest[device] = o
					}
					w.orders = append(w.orders, &kgo.Record{Topic: "dispatch.commands.v1", Value: must(s)})
				},
				"someone forges an order": func(t *rapid.T) {
					device := home.Draw(t, "home")
					s := testFleet.command(device, 9, 9, 0)
					s.Signature = testFleet.evidence(device, "x").GetEvidence().GetSignature()
					w.orders = append(w.orders, &kgo.Record{Topic: "dispatch.commands.v1", Value: must(s)})
				},
				"instance reads": func(t *rapid.T) { w.catchUp(pick(t, "instance", 2), rapid.IntRange(1, 5).Draw(t, "records")) },
				"instance is killed": func(t *rapid.T) {
					i := pick(t, "instance", 2)
					old := w.instances[i].kafka
					w.cut(func(l *link) bool { return l.instance == i })
					synctest.Wait()
					old.mu.Lock() // what was in flight reached Kafka up to some point, and nobody heard the answer
					for _, r := range old.waiting[:rapid.IntRange(0, len(old.waiting)).Draw(t, "arrived")] {
						old.store(r.record)
					}
					old.mu.Unlock()
					old.stop()
					w.start(i)
				},
				"time passes": func(t *rapid.T) { time.Sleep(time.Duration(rapid.IntRange(1, 60).Draw(t, "seconds")) * time.Second) },
				"":            w.check,
			})
			w.settle()
			w.check(rt)
			w.checkAtRest(rt)
		})
	})
}
