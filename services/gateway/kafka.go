package main

import (
	"context"
	"errors"
	"fmt"
	"log/slog"
	"strings"
	"sync"
	"time"

	"github.com/twmb/franz-go/pkg/kadm"
	"github.com/twmb/franz-go/pkg/kgo"
	"github.com/twmb/franz-go/plugin/kotel"
)

// kafka holds one client per promise, so that a full live buffer can never delay evidence.
type kafka struct {
	ctx      context.Context //nolint:containedctx // see newKafka
	evidence *kgo.Client
	live     *kgo.Client
	orders   *kgo.Client
	log      *slog.Logger
	topics   sync.Map // the id every topic had when it was first seen
}

// everyTopic this service reads or writes.
var everyTopic = []string{
	"dispatch.commands.v1", "sim.clock.v1", "telemetry.readings.v1",
	"device.evidence.v1", "meter.readings.v1", "device.state.v1", "device.acks.v1",
}

// newKafka connects lazily: it succeeds while no broker is there. ctx ends the waiting of all records at once. A stream's
// own context must never reach a record: franz-go batches the records of many streams per partition, looks at the
// context of the first one only, and fails the whole partition with it.
func newKafka(ctx context.Context, brokers string, log *slog.Logger) (*kafka, error) {
	k := &kafka{ctx: ctx, log: log}
	for _, c := range []struct {
		client **kgo.Client
		opts   []kgo.Opt
	}{
		{&k.evidence, []kgo.Opt{ // idempotent, acks=all, retries without end: the library's defaults, spelled out where they matter
			kgo.RequiredAcks(kgo.AllISRAcks()),
			kgo.UnknownTopicRetries(-1), // a broker that is starting may not know its topics yet
			kgo.ProducerLinger(0),
			kgo.MaxBufferedRecords(evidenceBudget / recordOverhead), // the budget is always spent first
			kgo.WithHooks(kotel.NewTracer()),
		}},
		{&k.live, []kgo.Opt{
			kgo.DisableIdempotentWrite(), kgo.RequiredAcks(kgo.LeaderAck()),
			kgo.RecordDeliveryTimeout(2 * time.Second),
			kgo.MaxBufferedBytes(32 << 20),
		}},
		{&k.orders, []kgo.Opt{
			kgo.ConsumeTopics("dispatch.commands.v1", "sim.clock.v1"),
			kgo.ConsumeResetOffset(kgo.NewOffset().AtStart()),
			// Transaction markers take offsets too. Without them "read up to the end" might never come true.
			kgo.FetchIsolationLevel(kgo.ReadCommitted()), kgo.KeepControlRecords(),
		}},
	} {
		client, err := kgo.NewClient(append(c.opts,
			kgo.SeedBrokers(strings.Split(brokers, ",")...), kgo.ClientID("gateway"),
			kgo.ProducerBatchCompression(kgo.GzipCompression()), // what the topics store; snappy, the default, broke a Java reader
			kgo.WithLogger(kafkaLog{log}))...)
		if err != nil {
			return nil, err
		}
		*c.client = client
	}
	return k, nil
}

func (k *kafka) keep(r *kgo.Record, done func(error)) {
	k.evidence.Produce(k.ctx, r, func(_ *kgo.Record, err error) { done(err) })
}

func (k *kafka) offer(r *kgo.Record, done func(error)) {
	k.live.TryProduce(k.ctx, r, func(_ *kgo.Record, err error) { done(err) })
}

func (k *kafka) close() {
	k.evidence.Close()
	k.live.Close()
	k.orders.Close()
}

type partition struct {
	topic string
	id    int32
}

// follow reads both topics from their beginning, for ever, without a consumer group: every instance sees every order and
// there is no offset to commit or to lose. It calls caughtUp once, when all that existed at the start has been read.
// handle is called from several goroutines, in order within a partition.
func (k *kafka) follow(ctx context.Context, handle func(*kgo.Record), caughtUp func()) {
	missing := k.history(ctx)
	for ctx.Err() == nil {
		if missing != nil && len(missing) == 0 {
			caughtUp()
			missing = nil
		}
		fetches := k.orders.PollFetches(ctx)
		// Partitions in parallel, because checking signatures is most of the work; a home's orders share a partition.
		var partitions sync.WaitGroup
		fetches.EachPartition(func(p kgo.FetchTopicPartition) {
			partitions.Go(func() {
				for _, r := range p.Records {
					if !r.Attrs.IsControl() {
						handle(r)
					}
				}
			})
		})
		partitions.Wait()
		fetches.EachRecord(func(r *kgo.Record) {
			p := partition{r.Topic, r.Partition}
			if end, waiting := missing[p]; waiting && r.Offset+1 >= end {
				delete(missing, p)
			}
		})
	}
}

// history is the end of every partition that holds something now. It asks until Kafka answers.
func (k *kafka) history(ctx context.Context) map[partition]int64 {
	admin := kadm.NewClient(k.orders)
	topics := k.orders.GetConsumeTopics()
	for {
		starts, err := admin.ListStartOffsets(ctx, topics...)
		if err == nil {
			err = starts.Error()
		}
		var ends kadm.ListedOffsets
		if err == nil {
			ends, err = admin.ListCommittedOffsets(ctx, topics...)
		}
		if err == nil {
			err = ends.Error()
		}
		if err == nil {
			missing := map[partition]int64{}
			ends.Each(func(end kadm.ListedOffset) {
				if start, _ := starts.Lookup(end.Topic, end.Partition); start.Offset < end.Offset {
					missing[partition{end.Topic, end.Partition}] = end.Offset
				}
			})
			return missing
		}
		if ctx.Err() != nil {
			return nil
		}
		k.log.Warn("order history not available yet", "error", err)
		select {
		case <-ctx.Done():
		case <-time.After(time.Second):
		}
	}
}

// errReplaced: a topic of the same name is another one. The client never goes over to it by itself, and making it forget
// the old one could repeat sequence numbers, which a broker drops as duplicates. A new process has neither problem.
var errReplaced = errors.New("was replaced")

// check says whether a broker answers and still has the topics this process began with.
func (k *kafka) check(ctx context.Context) error {
	ctx, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	found, err := kadm.NewClient(k.evidence).ListTopics(ctx, everyTopic...)
	if err != nil {
		return fmt.Errorf("kafka does not answer: %w", err)
	}
	for _, topic := range found.Sorted() {
		if topic.Err != nil {
			return fmt.Errorf("kafka topic %s: %w", topic.Topic, topic.Err)
		}
		if first, _ := k.topics.LoadOrStore(topic.Topic, topic.ID); first != topic.ID {
			return fmt.Errorf("kafka topic %s %w", topic.Topic, errReplaced)
		}
	}
	return nil
}

// replaced returns when a topic was replaced, or when ctx ends.
func (k *kafka) replaced(ctx context.Context) error {
	for {
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-time.After(2 * time.Second):
			if err := k.check(ctx); errors.Is(err, errReplaced) {
				return err
			}
		}
	}
}

// kafkaLog writes the client's own warnings as our JSON lines.
type kafkaLog struct{ log *slog.Logger }

func (kafkaLog) Level() kgo.LogLevel { return kgo.LogLevelWarn }

func (l kafkaLog) Log(level kgo.LogLevel, msg string, keyvals ...any) {
	to := slog.LevelWarn
	if level == kgo.LogLevelError {
		to = slog.LevelError
	}
	l.log.Log(context.Background(), to, "kafka client: "+msg, keyvals...)
}
