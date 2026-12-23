//go:build integration

package main

import (
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/tls"
	"crypto/x509"
	"encoding/hex"
	"fmt"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"testing"
	"time"

	"github.com/twmb/franz-go/pkg/kadm"
	"github.com/twmb/franz-go/pkg/kgo"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials"
	"google.golang.org/grpc/status"

	gatewayv1 "github.com/vpetreski/ballast/contracts/gen/go/ballast/gateway/v1"
)

// These tests use the Kafka, the topics and the keys of a running stack; ./check starts them. The gateway is this test
// binary started a second time as main, so that it can be killed like the real one.

const asGateway = "RUN_AS_GATEWAY"

func TestMain(m *testing.M) {
	if os.Getenv(asGateway) != "" {
		main()
		return
	}
	os.Exit(m.Run())
}

// started makes message ids and orders of this run different from those of earlier runs on the same topics.
var started = time.Now().UnixMilli()

func brokers() string {
	if b := os.Getenv("KAFKA_BROKERS"); b != "" {
		return b
	}
	return "kafka:9092"
}

func realFleet(t testing.TB) fleet {
	t.Helper()
	seed, err := os.ReadFile("/keys/edge/fleet.seed")
	if err != nil {
		t.Fatal(err)
	}
	digits, err := os.ReadFile("/keys/dispatch/signing.key")
	if err != nil {
		t.Fatal(err)
	}
	dispatch, err := hex.DecodeString(string(digits))
	if err != nil {
		t.Fatal("signing.key is not hex") // the key itself stays out of the log
	}
	return fleet{seed: string(seed), dispatch: ed25519.NewKeyFromSeed(dispatch)}
}

type process struct {
	*exec.Cmd
	exited chan struct{}
	err    error // valid once exited is closed
}

func startGateway(t testing.TB, env ...string) *process {
	t.Helper()
	p := &process{Cmd: exec.Command(os.Args[0]), exited: make(chan struct{})}
	p.Env = append(os.Environ(), asGateway+"=1", "KAFKA_BROKERS="+brokers(), "GOMEMLIMIT=200MiB")
	p.Env = append(p.Env, env...)
	var out bytes.Buffer
	p.Stdout, p.Stderr = &out, &out
	if err := p.Start(); err != nil {
		t.Fatal(err)
	}
	go func() {
		p.err = p.Wait()
		close(p.exited)
	}()
	t.Cleanup(func() {
		p.kill()
		if t.Failed() {
			t.Logf("gateway said:\n%s", out.String())
		}
	})
	eventually(t, 30*time.Second, "the gateway is healthy", func() bool { return health("7420") == http.StatusOK })
	return p
}

func (p *process) kill() {
	p.Process.Kill()
	<-p.exited
}

// startSecond runs another instance inside this process, on ports 17420 and 17421.
func startSecond(t testing.TB) (stop func()) {
	t.Helper()
	ctx, cancel := context.WithCancel(context.Background())
	ended := make(chan error, 1)
	go func() {
		ended <- run(ctx, config{brokers: brokers(), keys: "/keys", health: ":17420", devices: ":17421"}, quiet())
	}()
	return func() {
		cancel()
		if err := <-ended; err != nil {
			t.Error(err)
		}
	}
}

func health(port string) int {
	client := http.Client{Timeout: 3 * time.Second}
	answer, err := client.Get("http://127.0.0.1:" + port + "/healthz")
	if err != nil {
		return 0
	}
	defer answer.Body.Close()
	return answer.StatusCode
}

func eventually(t testing.TB, within time.Duration, what string, ok func() bool) {
	t.Helper()
	for deadline := time.Now().Add(within); time.Now().Before(deadline); time.Sleep(20 * time.Millisecond) {
		if ok() {
			return
		}
	}
	t.Fatalf("not within %s: %s", within, what)
}

func clientTLS(t testing.TB) *tls.Config {
	t.Helper()
	own, err := tls.LoadX509KeyPair("/keys/edge/concentrator.crt", "/keys/edge/concentrator.key")
	if err != nil {
		t.Fatal(err)
	}
	ca, err := os.ReadFile("/keys/public/ca.crt")
	if err != nil {
		t.Fatal(err)
	}
	pool := x509.NewCertPool()
	pool.AppendCertsFromPEM(ca)
	return &tls.Config{Certificates: []tls.Certificate{own}, RootCAs: pool, ServerName: "gateway"}
}

func dial(t testing.TB, port string, config *tls.Config) *grpc.ClientConn {
	t.Helper()
	conn, err := grpc.NewClient("127.0.0.1:"+port, grpc.WithTransportCredentials(credentials.NewTLS(config)))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { conn.Close() })
	return conn
}

// uplink keeps one concentrator connected, as edge has to: reconnect, say Hello, send the unconfirmed again.
type uplink struct {
	*concentrator
	send chan *gatewayv1.ConnectRequest
	ends []error // how each stream ended
}

func (u *uplink) run(ctx context.Context, conn *grpc.ClientConn) {
	for ctx.Err() == nil {
		err := u.stream(ctx, conn)
		u.mu.Lock()
		u.ends = append(u.ends, err)
		u.mu.Unlock()
		time.Sleep(50 * time.Millisecond)
	}
}

func (u *uplink) stream(ctx context.Context, conn *grpc.ClientConn) error {
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()
	st, err := gatewayv1.NewDeviceGatewayServiceClient(conn).Connect(ctx)
	if err != nil {
		return err
	}
	go func() {
		for _, f := range append([]*gatewayv1.ConnectRequest{hello(u.homes...)}, u.resend()...) {
			if st.Send(f) != nil {
				return
			}
		}
		for {
			select {
			case <-ctx.Done():
				return
			case f := <-u.send:
				if st.Send(f) != nil {
					return // it is remembered and goes up again on the next stream
				}
			}
		}
	}()
	for {
		f, err := st.Recv()
		if err != nil {
			return err
		}
		u.receive(f)
	}
}

func connect(t testing.TB, conn *grpc.ClientConn, f fleet, homes ...string) *uplink {
	t.Helper()
	ctx, cancel := context.WithCancel(context.Background())
	t.Cleanup(cancel)
	u := &uplink{newConcentrator(f.keyring(homes...), &clock{}, homes...), make(chan *gatewayv1.ConnectRequest, 100_000), nil}
	go u.run(ctx, conn)
	return u
}

func (u *uplink) keep(f *gatewayv1.ConnectRequest) {
	u.remember(f)
	u.send <- f
}

func kafkaClient(t testing.TB, opts ...kgo.Opt) *kgo.Client {
	t.Helper()
	client, err := kgo.NewClient(append(opts, kgo.SeedBrokers(brokers()))...)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(client.Close)
	return client
}

func publish(t testing.TB, client *kgo.Client, f fleet, home string, version int64) {
	t.Helper()
	r := &kgo.Record{Topic: "dispatch.commands.v1", Key: []byte(home), Value: must(f.command(home, started, version, 0))}
	if err := client.ProduceSync(context.Background(), r).FirstErr(); err != nil {
		t.Fatal(err)
	}
}

var evidenceTopics = []string{"device.evidence.v1", "meter.readings.v1", "device.acks.v1", "device.state.v1"}

// inKafka reads what was written to these topics since this run started.
func inKafka(t testing.TB, topics ...string) []*kgo.Record {
	t.Helper()
	ctx, cancel := context.WithTimeout(context.Background(), time.Minute)
	defer cancel()
	admin := kadm.NewClient(kafkaClient(t))
	starts, err := admin.ListOffsetsAfterMilli(ctx, started, topics...)
	if err != nil {
		t.Fatal(err)
	}
	ends, err := admin.ListEndOffsets(ctx, topics...)
	if err != nil {
		t.Fatal(err)
	}
	left := int64(0)
	ends.Each(func(end kadm.ListedOffset) {
		start, _ := starts.Lookup(end.Topic, end.Partition)
		left += end.Offset - start.Offset
	})
	client := kafkaClient(t, kgo.ConsumePartitions(starts.KOffsets()))
	var records []*kgo.Record
	for int64(len(records)) < left {
		fetches := client.PollFetches(ctx)
		if err := fetches.Err0(); err != nil {
			t.Fatal(err)
		}
		records = append(records, fetches.Records()...)
	}
	return records
}

func idsInKafka(t testing.TB) map[string]int {
	ids := map[string]int{}
	for _, r := range inKafka(t, evidenceTopics...) {
		ids[recordID(r)]++
	}
	return ids
}

func checkNothingLost(t testing.TB, uplinks ...*uplink) {
	t.Helper()
	stored := idsInKafka(t)
	sent, confirmed, twice, cuts := 0, 0, 0, map[string]int{}
	for _, u := range uplinks {
		u.mu.Lock()
		if len(u.faults) > 0 {
			t.Error(u.faults)
		}
		for _, id := range u.queue {
			if stored[id] == 0 {
				t.Errorf("%s was confirmed=%v and is not in Kafka", id, u.confirmed[id])
			}
			if stored[id] > 1 {
				twice++
			}
		}
		for _, err := range u.ends {
			cuts[err.Error()]++
		}
		sent += len(u.queue)
		confirmed += len(u.confirmed)
		u.mu.Unlock()
	}
	t.Logf("%d frames sent, %d confirmed, all in Kafka, %d of them more than once", sent, confirmed, twice)
	if len(cuts) > 0 {
		t.Logf("streams that ended: %v", cuts)
	}
}

func TestStackEverythingArrivesThroughMutualTLS(t *testing.T) {
	f := realFleet(t)
	startGateway(t, "OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:1") // nobody listens there, and that must not matter
	home := "home-00001"
	u := connect(t, dial(t, "7421", clientTLS(t)), f, home)
	id := func(kind string) string { return fmt.Sprintf("%s-%d", kind, started) }
	evidence, meter := f.evidence(home, id("evidence")), f.meter(home, id("meter"))
	for _, frame := range []*gatewayv1.ConnectRequest{evidence, meter, state(home, id("state")), ack(home, id("ack"))} {
		u.keep(frame)
	}
	u.send <- reading(home, started)
	dispatch := kafkaClient(t)
	publish(t, dispatch, f, home, 1)
	eventually(t, 10*time.Second, "four confirmations and an order", func() bool {
		epoch, version := u.holds(home)
		return u.waiting() == 0 && epoch == started && version == 1
	})
	checkNothingLost(t, u)
	for topic, sent := range map[string][]byte{"device.evidence.v1": must(evidence.GetEvidence()), "meter.readings.v1": must(meter.GetMeter())} {
		if !slices.ContainsFunc(inKafka(t, topic), func(r *kgo.Record) bool {
			return string(r.Key) == home && bytes.Equal(r.Value, sent) && len(r.Headers) == 1 && r.Headers[0].Key == "traceparent"
		}) {
			t.Errorf("%s does not hold the signed bytes as they were sent, with a trace context", topic)
		}
	}
	eventually(t, 5*time.Second, "the live reading is in Kafka", func() bool {
		return slices.ContainsFunc(inKafka(t, "telemetry.readings.v1"), func(r *kgo.Record) bool {
			return bytes.Equal(r.Value, must(reading(home, started).GetReading()))
		})
	})
}

func TestStackTheDoorIsClosedToStrangers(t *testing.T) {
	startGateway(t)
	noCertificate := clientTLS(t)
	noCertificate.Certificates = nil
	oldProtocol := clientTLS(t)
	oldProtocol.MaxVersion = tls.VersionTLS12
	for name, config := range map[string]*tls.Config{"no certificate": noCertificate, "TLS 1.2": oldProtocol} {
		ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		st, err := gatewayv1.NewDeviceGatewayServiceClient(dial(t, "7421", config)).Connect(ctx)
		if err == nil {
			_, err = st.Recv()
		}
		if status.Code(err) != codes.Unavailable {
			t.Errorf("%s: got %v", name, err)
		}
		cancel()
	}
}

// Two instances. A home misses orders while it is offline, returns at the other instance, and later at one that has just
// been started. No instance tells another anything: each reads the topic by itself.
func TestStackAnOfflineHomeGetsItsNewestOrderFromAnyInstance(t *testing.T) {
	f := realFleet(t)
	first := startGateway(t)
	stopSecond := startSecond(t)
	eventually(t, 30*time.Second, "the second instance is healthy", func() bool { return health("17420") == http.StatusOK })

	home, dispatch := "home-00002", kafkaClient(t)
	publish(t, dispatch, f, home, 1)
	publish(t, dispatch, f, home, 3)
	publish(t, dispatch, f, home, 2) // late
	u := connect(t, dial(t, "17421", clientTLS(t)), f, home)
	eventually(t, 10*time.Second, "order 3 through the second instance", func() bool { _, v := u.holds(home); return v == 3 })

	first.kill()
	publish(t, dispatch, f, home, 4)
	startGateway(t)
	late := connect(t, dial(t, "7421", clientTLS(t)), f, home)
	eventually(t, 10*time.Second, "order 4 after a restart", func() bool { _, v := late.holds(home); return v == 4 })
	publish(t, dispatch, f, home, 5)
	eventually(t, 10*time.Second, "order 5 while connected", func() bool { _, v := late.holds(home); return v == 5 })
	stopSecond()
}

func TestStackKilledInTheMiddleOfABurstLosesNothing(t *testing.T) {
	f := realFleet(t)
	p := startGateway(t)
	homes := homeNames(101, 200)
	u := connect(t, dial(t, "7421", clientTLS(t)), f, homes...)
	for round := range 3 {
		var burst []*gatewayv1.ConnectRequest
		for n := range 20 {
			for _, home := range homes {
				burst = append(burst, f.evidence(home, fmt.Sprintf("kill-%d-%s-%d-%d", started, home, round, n)))
			}
		}
		before := u.confirmations()
		for _, frame := range burst { // signed already, so nothing but the gateway decides how long the burst takes
			u.keep(frame)
		}
		eventually(t, 10*time.Second, "the burst has begun", func() bool { return u.confirmations() > before })
		p.kill()
		left := u.waiting()
		if left == 0 {
			t.Fatal("the burst was over before the kill")
		}
		t.Logf("killed with %d frames unconfirmed", left)
		p = startGateway(t)
	}
	eventually(t, 60*time.Second, "everything is confirmed", func() bool { return u.waiting() == 0 })
	checkNothingLost(t, u)
}

func TestStackSIGTERMConfirmsWhatItTookAndExits(t *testing.T) {
	f := realFleet(t)
	p := startGateway(t)
	home := "home-00003"
	u := connect(t, dial(t, "7421", clientTLS(t)), f, home)
	var burst []*gatewayv1.ConnectRequest
	for n := range 5000 {
		burst = append(burst, f.evidence(home, fmt.Sprintf("term-%d-%d", started, n)))
	}
	for _, frame := range burst {
		u.keep(frame)
	}
	eventually(t, 10*time.Second, "the burst has begun", func() bool { return u.confirmations() > 0 })
	began := time.Now()
	p.Process.Signal(syscall.SIGTERM)
	select {
	case <-p.exited:
		if p.err != nil {
			t.Fatalf("exit: %v", p.err)
		}
	case <-time.After(10 * time.Second):
		t.Fatal("still running after 10 s")
	}
	t.Logf("stopped in %s with %d frames left to the home", time.Since(began).Round(time.Millisecond), u.waiting())
	if u.waiting() == 0 {
		t.Fatal("the burst was over before the signal")
	}
	eventually(t, 5*time.Second, "the home has read all it was told", func() bool {
		u.mu.Lock()
		defer u.mu.Unlock()
		return len(u.ends) > 0
	})
	stored := idsInKafka(t)
	u.mu.Lock()
	for id := range u.unconfirmed {
		if stored[id] > 0 {
			t.Errorf("%s is in Kafka and the home was not told", id)
		}
	}
	u.mu.Unlock()
	startGateway(t)
	eventually(t, 60*time.Second, "everything is confirmed", func() bool { return u.waiting() == 0 })
	checkNothingLost(t, u)
}

// The concentrator that never reads shares one TCP connection with a healthy one: HTTP/2 must keep them apart too.
func TestStackAStuckStreamDoesNotSlowItsNeighbourOnTheSameConnection(t *testing.T) {
	f := realFleet(t)
	startGateway(t)
	conn := dial(t, "7421", clientTLS(t))
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	stuck, err := gatewayv1.NewDeviceGatewayServiceClient(conn).Connect(ctx)
	if err != nil {
		t.Fatal(err)
	}
	var sent sync.WaitGroup
	sent.Add(1)
	blocked := make(chan struct{})
	go func() {
		defer sent.Done()
		stuck.Send(hello("home-00004"))
		frame := f.evidence("home-00004", strings.Repeat("x", 4096)) // the long id fills the way back sooner
		for {
			timer := time.AfterFunc(2*time.Second, func() { close(blocked) })
			if stuck.Send(frame) != nil {
				return
			}
			timer.Stop()
		}
	}()
	select {
	case <-blocked:
	case <-time.After(60 * time.Second):
		t.Fatal("the gateway kept reading from a concentrator that never listens")
	}
	u := connect(t, conn, f, "home-00005")
	var worst time.Duration
	for n := range 100 {
		began := time.Now()
		u.keep(f.evidence("home-00005", fmt.Sprintf("neighbour-%d-%d", started, n)))
		eventually(t, 5*time.Second, "a confirmation", func() bool { return u.waiting() == 0 })
		worst = max(worst, time.Since(began))
	}
	t.Logf("neighbour confirmed 100 of 100, slowest %s (checked every 20 ms)", worst.Round(time.Millisecond))
	cancel()
	sent.Wait()
}

// docker asks the Docker daemon to do something with this stack's Kafka container.
func docker(t testing.TB, action string) {
	t.Helper()
	client := http.Client{Timeout: 60 * time.Second, Transport: &http.Transport{
		DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
			return (&net.Dialer{}).DialContext(ctx, "unix", "/var/run/docker.sock")
		},
	}}
	answer, err := client.Post("http://docker/containers/"+os.Getenv("KAFKA_CONTAINER")+"/"+action, "", nil)
	if err != nil {
		t.Fatal(err)
	}
	defer answer.Body.Close()
	if answer.StatusCode >= 300 {
		t.Fatalf("docker %s: %s", action, answer.Status)
	}
}

func (p *process) residentMiB(t testing.TB) int {
	t.Helper()
	text, err := os.ReadFile(filepath.Join("/proc", strconv.Itoa(p.Process.Pid), "status"))
	if err != nil {
		t.Fatal(err)
	}
	for line := range strings.Lines(string(text)) {
		if value, ok := strings.CutPrefix(line, "VmRSS:"); ok {
			kb, _ := strconv.Atoi(strings.Fields(value)[0])
			return kb >> 10
		}
	}
	return 0
}

// cpuSeconds the process has used so far; Linux counts in hundredths.
func (p *process) cpuSeconds(t testing.TB) float64 {
	t.Helper()
	text, err := os.ReadFile(filepath.Join("/proc", strconv.Itoa(p.Process.Pid), "stat"))
	if err != nil {
		t.Fatal(err)
	}
	fields := strings.Fields(string(text[bytes.LastIndexByte(text, ')')+1:]))
	user, _ := strconv.Atoi(fields[11])
	system, _ := strconv.Atoi(fields[12])
	return float64(user+system) / 100
}

// A topic of the same name that is another one, as after a new Kafka: the client would refuse every record for ever.
func TestStackAReplacedTopicEndsTheProcessAndANewOneServes(t *testing.T) {
	const topic = "telemetry.readings.v1" // nobody misses it
	p := startGateway(t)
	time.Sleep(3 * time.Second) // it has looked at its topics at least once
	ctx, admin := context.Background(), kadm.NewClient(kafkaClient(t))
	before, err := admin.ListTopics(ctx, topic)
	if err != nil {
		t.Fatal(err)
	}
	if _, err := admin.DeleteTopic(ctx, topic); err != nil {
		t.Fatal(err)
	}
	eventually(t, 10*time.Second, "health says no without the topic", func() bool { return health("7420") == http.StatusServiceUnavailable })
	eventually(t, 10*time.Second, "the topic is there again", func() bool {
		_, err := admin.CreateTopic(ctx, int32(len(before[topic].Partitions)), 1, nil, topic)
		return err == nil
	})
	select {
	case <-p.exited:
		if p.err == nil {
			t.Fatal("it stopped as if it had been asked to")
		}
	case <-time.After(20 * time.Second):
		t.Fatal("it goes on with a topic that is gone")
	}
	u := connect(t, dial(t, "7421", clientTLS(t)), realFleet(t), "home-00006")
	u.keep(realFleet(t).evidence("home-00006", fmt.Sprintf("replaced-%d", started)))
	startGateway(t)
	eventually(t, 10*time.Second, "evidence is confirmed", func() bool { return u.waiting() == 0 })
	checkNothingLost(t, u)
}

// The broker stops for 20 seconds under load. Evidence waits, live readings are dropped, memory stays flat, and when the
// broker returns nothing is missing.
func TestStackKafkaGoneAndBack(t *testing.T) {
	if os.Getenv("KAFKA_CONTAINER") == "" {
		t.Skip("KAFKA_CONTAINER is not set")
	}
	f := realFleet(t)
	p := startGateway(t)
	conn := dial(t, "7421", clientTLS(t))
	var uplinks []*uplink
	for c := range 10 {
		uplinks = append(uplinks, connect(t, conn, f, homeNames(1001+100*c, 1100+100*c)...))
	}
	stop := make(chan struct{})
	var load sync.WaitGroup
	for _, u := range uplinks {
		load.Go(func() { // each home: 10 readings a second, evidence every 5 s; more, and signing it starves this process
			for n := int64(0); ; n++ {
				select {
				case <-stop:
					return
				case <-time.After(100 * time.Millisecond):
				}
				for i, home := range u.homes {
					select { // a real concentrator drops live readings too when the stream is paused
					case u.send <- reading(home, started*100+n):
					default:
					}
					if n%50 == int64(i%50) {
						u.keep(f.evidence(home, fmt.Sprintf("outage-%d-%s-%d", started, home, n)))
					}
				}
			}
		})
	}
	time.Sleep(3 * time.Second)
	before := p.residentMiB(t)
	docker(t, "stop?t=5")
	eventually(t, 10*time.Second, "health says no", func() bool { return health("7420") == http.StatusServiceUnavailable })
	stopSecond := startSecond(t) // an instance that starts now has to wait for Kafka, not die
	most, worked, outage := 0, p.cpuSeconds(t), time.Now()
	for range 20 {
		time.Sleep(time.Second)
		most = max(most, p.residentMiB(t))
	}
	t.Logf("without Kafka the gateway used %.1f processors, a build with the race detector",
		(p.cpuSeconds(t)-worked)/time.Since(outage).Seconds())
	waiting, asked := 0, 0
	for _, u := range uplinks {
		waiting += u.waiting()
		u.mu.Lock()
		if slices.ContainsFunc(u.slowDowns, func(ms int32) bool { return ms > 0 }) {
			asked++
		}
		u.mu.Unlock()
	}
	select {
	case <-p.exited:
		t.Fatal("the gateway died with Kafka")
	default:
	}
	asking := time.Now()
	eventually(t, 10*time.Second, "an instance started without Kafka says no", func() bool { return health("17420") == http.StatusServiceUnavailable })
	t.Logf("an instance started without Kafka said no after %s", time.Since(asking).Round(time.Millisecond))
	docker(t, "start")
	for _, port := range []string{"7420", "17420"} {
		eventually(t, 60*time.Second, "health says yes on "+port, func() bool { return health(port) == http.StatusOK })
	}
	stopSecond()
	close(stop)
	load.Wait()
	for _, u := range uplinks {
		eventually(t, 60*time.Second, "everything is confirmed", func() bool { return u.waiting() == 0 })
	}
	checkNothingLost(t, uplinks...)
	t.Logf("resident memory: %d MiB before, at most %d MiB during 20 s without Kafka; %d frames waited in the homes; %d of %d concentrators were asked to slow down",
		before, most, waiting, asked, len(uplinks))
	if waiting == 0 || asked != len(uplinks) {
		t.Error("the outage was not felt: this test shows nothing")
	}
	if most > 200 {
		t.Errorf("resident memory reached %d MiB", most)
	}
}
