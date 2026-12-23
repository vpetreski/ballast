# gateway

The front door for the homes: every concentrator holds one gRPC stream over mutual TLS, and the gateway carries what
comes up into Kafka and what dispatch orders back down. It keeps no database. It cannot forge or change an order, evidence or
a meter reading, because those are signed end to end. It is trusted with the rest: to say `Durable` only when Kafka has the
frame, because the home then deletes it; to pass on live readings, device states and acknowledgements unchanged, because those
are not signed; and to hold nothing back.

## Why Go

The work is thousands of small waits: for a frame, for Kafka, for a slow reader. Goroutines let each stream be written
as three short loops that block, and a blocked loop costs a few kilobytes and stops nobody else. gRPC and a complete
Kafka client exist as plain Go libraries, and the result is one static binary in an empty container.

## How it works

```
 concentrator                          gateway (one session per stream)                         Kafka
 ────────────                 ┌───────────────────────────────────────────────┐
  Reading ──────┐             │        ┌─► live: one place per home ─► pump ──┼──► telemetry.readings.v1
  Evidence ─────┤  one        │  read ─┤                                      │
  Meter ────────┼─ stream ───►│        └─► verify ─► window ─► budget ────────┼──► device.evidence.v1, meter.readings.v1
  State, Ack ───┘             │                         ▲                     │    device.state.v1, device.acks.v1
                              │                         │ freed when sent     │         │ acks=all
  Durable ◄─────┐             │                         │                     │         ▼
  Command ◄─────┼─ stream ◄───│  write ◄── outbox ◄─────┴─────────────────────┼── acknowledged
  SlowDown ◄────┘             │              ▲                                │
                              └──────────────┼────────────────────────────────┘
                                        switchboard: newest order per home, ◄───── dispatch.commands.v1, from the
                                        which stream serves it                     beginning, every instance
```

**Orders.** On start an instance reads `dispatch.commands.v1` and `sim.clock.v1` from the beginning, keeps the newest
valid order of each home in memory, and only then opens its door. `Hello` names the homes behind a stream; they get
their newest order at once and later ones as they arrive. So a home that was offline gets its order when it returns, at
any instance and also after a restart, and there is no state to lose. "Newest" is the highest `(epoch, version)`. If the
newest has expired, nothing is sent: an older order was superseded and must not come back.

**Several instances.** Each reads the whole topic, without a consumer group, because a home may connect to any of them.
Nothing is coordinated and nothing is committed. The cost is that every instance reads, verifies and remembers every
order, and that a restart takes as long as reading what the topic keeps, seven days:

| Orders in the topic | Size | Read and verified by a new instance in |
|---|---|---|
| 420,000 (10,000 homes, six orders a day, seven days) | 96 MB | 2.2 s |

`services/gateway/check load TestLoadOrderHistory`. When this gets too slow, the way out is a compacted topic beside this one.

## The hard part: two opposite promises on one stream

A live reading may be lost but must never wait. Evidence may wait but must never be lost. Both arrive on the same
stream, so whatever the gateway does to one it does to the other, unless it is careful.

| | Live | Evidence |
|---|---|---|
| Kafka is slow | newer readings replace older ones | the gateway stops reading the stream |
| Bounded by | one reading per home waiting, one in flight ([live.go](live.go)) | 64 frames per stream and 64 MiB in all ([session.go](session.go), `keep`) |
| The home learns | `SlowDown`: send no more often than one round to Kafka takes; 0 when it is over | `Durable`, only after `acks=all` |
| Kafka client | gives up after 2 s | never gives up |

Not reading is the whole backpressure mechanism: HTTP/2 stops granting the concentrator room to send, and the evidence
stays where it is safe, in the home. Live readings behind it are then late, which is within their promise. The other
direction keeps working: a paused stream still delivers orders.

Three details decide whether this is true:

- **A place in the window is freed when `Durable` was sent, not when Kafka answered.** Otherwise a concentrator that
  sends but never listens would grow a queue of confirmations.
- **A stream's context never reaches a Kafka record.** franz-go batches records of many streams per partition, looks at
  the context of the first one only, and fails the whole partition with it: one concentrator hanging up would fail the evidence
  of others ([kafka.go](kafka.go), `newKafka`).
- **Nobody who fills an outbox ever waits** ([outbox.go](outbox.go)). It holds one order per home, one confirmation per
  window place and one `SlowDown`, so the loop that routes orders cannot be held up by a dead concentrator.

**When Kafka itself was replaced,** its topics have the old names and are others. The client refuses them for as long as it lives, on purpose: its
sequence numbers belong to the old ones. So the gateway compares the ids of its topics every two seconds. While one is missing, `/healthz` says 503 and which;
when one was replaced, the process ends with an error, and Docker starts a new one ([kafka.go](kafka.go), `check`). The homes send again what was
not confirmed. What the old Kafka had confirmed is gone with it.

What the tests show:

| Claim | Test |
|---|---|
| Whatever the interleaving of connections, cuts, kills, lag, late answers, forged and repeated orders: a home holds its newest order unless it expired, no evidence is lost, nothing is `Durable` before Kafka has it | `TestNothingIsLostWhateverHappens` (rapid, fake clock) |
| Killed with SIGKILL three times in the middle of a burst: nothing lost | `TestStackKilledInTheMiddleOfABurstLosesNothing` |
| Kafka stopped for 20 s under load: evidence waits, live drops, health says 503, memory stays flat | `TestStackKafkaGoneAndBack` |
| After a topic was replaced, health says why, the process ends, and the next one serves | `TestStackAReplacedTopicEndsTheProcessAndANewOneServes` |
| An instance started without Kafka says 503 and serves when Kafka is there | `TestStackKafkaGoneAndBack` |
| A stream that never reads does not slow its neighbour, even on the same TCP connection | `TestStackAStuckStreamDoesNotSlowItsNeighbourOnTheSameConnection` |
| SIGTERM confirms what was accepted and accepts nothing more | `TestStoppingConfirmsWhatWasAcceptedAndAcceptsNothingMore`, `TestStackSIGTERMConfirmsWhatItTookAndExits` |
| Forged, misattributed or anonymous frames are counted and never `Durable`; the stream survives them | `TestWhatIsNotProvenIsNotKept`, `FuzzFrames` |

"Nothing lost" does not mean "once": after a cut the same evidence comes again under the same message id, and the
consumers expect that.

## Numbers

10,000 homes behind 100 concentrators, one reading per home and second. First 20 s with 1,000 device states a second beside
them, then every home sends its evidence (150 samples) and its meter reading at the same moment. Latency is from frame
received to `Durable` sent, from the gateway's own metric, whose buckets are at most 5 % wide.

| `services/gateway/check load` | p50 | p99 |
|---|---|---|
| steady: 20,000 device states | 1.8 ms | 105 ms |
| burst: 10,000 evidence frames | 15 ms | 36 ms |
| burst: 10,000 meter frames | 15 ms | 36 ms |

The whole burst was confirmed at the concentrators after 109 ms; of 200,951 readings none was dropped; every confirmed
frame was found in Kafka afterwards. Gateway, homes and Kafka shared one laptop (Apple M4 Max, Docker with 16 processors
and 8 GB). The test also prints how late a loop that sleeps 10 ms woke up, here 17 ms at most, because a busy machine decides
the p99: in a run where it was 1,548 ms, the p99 of the evidence was 1,611 ms and 17,887 readings were dropped.

Memory while Kafka was stopped for 20 s and 3,860 frames waited in the homes: 136 MiB before, at most 144 MiB during it
(`services/gateway/check integration TestStackKafkaGoneAndBack`, a build with the race detector).

## Run and test only this module

Needs Docker, nothing else. From the repository root:

    services/gateway/check               # linter, unit tests and integration tests against real Kafka
    services/gateway/check unit          # with the race detector, no Kafka
    services/gateway/check integration   # also with the race detector
    services/gateway/check load
    services/gateway/check fuzz          # 60 s of arbitrary frames

`BALLAST_PROJECT` and `BALLAST_PORTS` choose the stack, as for `./ballast`. The integration tests stop and start that
stack's Kafka through the Docker socket.

With `OTEL_EXPORTER_OTLP_ENDPOINT` set (OTLP over HTTP), metrics `ballast.gateway.*`, traces and logs leave through it.
Live readings carry no trace context: one span per reading would cost more than the reading.

## What it deliberately does not do

- **Look inside evidence.** It checks the signature over the bytes and passes them on. Dispatch verifies again.
- **Remove duplicates.** It has nothing to remember them in. Every message keeps its id.
- **Tie a home to a certificate.** All concentrators share one client certificate here, so any of them may claim any home and
  receive its orders, or send its unsigned `Reading`, `DeviceState` and `CommandAck`. Orders and evidence stay safe because they are
  signed. A real deployment would give each concentrator its own certificate and check the list in `Hello` against it.
- **Reload keys.** A home added to `keys.csv` is known after a restart.
- **Protect against the loss of a broker's disk.** `acks=all` means all in-sync replicas, and the local Kafka has one.
