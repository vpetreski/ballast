# edge

Simulates a small island grid and up to ten thousand home batteries, and speaks for each of them to the gateway.
When the largest power station trips, every home answers the frequency it measures itself, signs what it did, and keeps
that evidence on disk until Kafka has it.

## Why Rust

The physics must take a thousand steps per second without a pause, on one core, beside a hundred encrypted streams. Rust
gives flat memory, no garbage collector, and a compiler that refuses to let the network touch the physics by accident.
The same crate compiles to WebAssembly, so the public demo runs this code and not a copy of it.

## How it works

```mermaid
flowchart LR
  subgraph process
    K["keeper<br/>one thread, one SQLite file"]
    W["world<br/>one thread, 1000 steps per scenario second"]
    C["concentrators<br/>one gRPC stream per 100 homes"]
    H["HTTP 7410"]
  end
  H -- "trip, faults" --> K
  K -- "orders, trip" --> W
  W -- "recordings" --> K
  W -. "readings, dropped if late" .-> C
  K -- "acks, evidence, meters, state" --> C
  C -- "judged orders, confirmed ids" --> K
  C <== "mutual TLS" ==> G[gateway]
  K -- "scenario clock" --> Q[(Kafka)]
```

| Crate | What it is |
|---|---|
| [`island-core`](crates/island-core/src) | The physics. Pure, `no_std`, no clock. |
| [`island-wasm`](crates/island-wasm/src/lib.rs) | The same physics in a browser, as one small class. |
| [`edge`](crates/edge/src) | This service. |
| [`contracts`](crates/contracts) | Code generated from `contracts/proto`. |
| [`fake-gateway`](crates/fake-gateway/src/lib.rs) | A gateway written from the contract alone, for the tests. |

**The physics** is one aggregated swing equation with a governor, load that eases with frequency, and relays that cut
customers off ([`grid.rs`](crates/island-core/src/grid.rs)). The homes act on the frequency of 0.1 s ago (case B), of 1.6 s
ago as if the cloud were in the loop (case C), or not at all (case A). They stay armed in all three.

**An order** is judged in [`home.rs`](crates/edge/src/home.rs): signature over the exact bytes first, then age, expiry and
capacity. The newest `(epoch, version)` is on disk before the ack leaves.

**A live reading** is worth something for a second. If its stream has no room, it is dropped and counted. `SlowDown`
stretches the time between two readings of a home. The homes of a stream then take turns, so that the gateway hears fewer of them each second
and never silence: at least one speaks in every second of the island. The stretch halves every ten seconds, and a `SlowDown` of zero or a new
stream ends it. Otherwise a home speaks once per scenario second at every speed.

**Evidence and meter reading** of a home begin with the first sample after its order took force, at most a tenth of a second
later, and end when the grid has been calm for 30 seconds. A home armed in the middle of a disturbance answers only for its own part.
If a newer order of the same award replaces the first in the middle, the home names the newer one and tells the time since then. **What it
exported before is in neither message, and nobody pays for it:** dispatch takes one evidence per home and event, and judges it by the
curve of the one order it names. Two orders do not begin a new part: one of the next award, because the event is settled
against the award it began in, and one that replaces another when the grid is calm again, because nothing is owed then.

**Everything else** is offered again until the gateway names its id in `Durable`, across reconnects and restarts.

## The hard part: a simulator that can be killed

The world changes a thousand times a second and must never wait for a disk. Yet a home that was killed in the middle of a trip
must still tell the whole trip, once.

So the disk does not hold the world. It holds the few things the world follows from: the trip, the orders and the moment each
took force, the faults and the charge of each battery. One thread, the [keeper](crates/edge/src/keeper.rs), writes them in batches, and only after
the commit does anything leave: to the gateway, to the physics or to the operator. The [world](crates/edge/src/world.rs)
has no clock and no randomness of its own, so after a crash it computes the same trip again from the beginning
(`World::advance`), and recordings that were already stored are not told twice.

The test `killed_at_any_moment_it_loses_nothing_and_doubles_nothing` kills the real process with SIGKILL with
unconfirmed acks, in the middle of a trip, with unconfirmed evidence, and once more to see that nothing is told again.

Three smaller traps, all in [`concentrator.rs`](crates/edge/src/concentrator.rs):

- A gRPC server may send its response headers only with its first message. A client that awaits the call before it sends
  waits for a peer that waits for it. Here the call and the sending are polled side by side.
- After a trip every home has evidence at the same moment. At most a hundred frames per stream wait for their
  confirmation, so a slow gateway is not asked for everything again and again.
- A hundred streams that lose their gateway together must not return together: the waits are random and grow.

## Run and test only this module

Needs Rust 1.100, `protoc`, `cmake` and a C compiler. From `services/edge`:

```sh
cargo test                          # units, properties, and the real binary against the fake gateway
cargo clippy --all-targets -- -D warnings && cargo fmt --check && cargo deny check
cargo bench -p island-core          # the cost of one step
```

One test needs a real Kafka with the topics of [`contracts/topics.toml`](../../contracts/topics.toml), so plain `cargo test` ignores it.
It writes a clock of its own into that Kafka, which confuses the services that run there. Take a fresh stack, and remove it afterwards:

```sh
../../ballast up
KAFKA_BROKERS=127.0.0.1:7492 cargo test -p edge --test process -- --ignored
../../ballast down
```

The browser module, from the repository root:
`docker build -f services/edge/Dockerfile --target wasm --output services/edge/pkg .`

| Number | Value | Command |
|---|---|---|
| One step with 10,000 homes, in the closed loop | 29 µs (27 to 31) | `cargo bench -p island-core` |
| So at speed 1, of one core | 3 % | the same, times 1000 steps per second |
| Allowed distance to the Python reference, cases A, B and C | 2 mHz, 0.2 MW | `cargo test -p island-core --test conformance` |
| Homes heard in a scenario second at speed 10, of 50 | 96 to 100 % on average over a trip on a quiet laptop, 91 to 97 % with other builds beside it; all 50 in the median second | the whole system, five trips each; `metric=reporting` of pulse's `/v1/telemetry/query`, second by second |
| The same with 10,000 homes, quiet | all in the median second; none of 1.5 million readings per trip dropped here | edge, gateway and pulse alone, three trips; `readings_dropped` in `/v1/state` |
| Memory with 10,000 homes, all armed | 42 MiB; at most 199 MiB in the worst case below | `BALLAST_HOMES=10000 ./ballast up`; `anon` in the container's `memory.stat` |
| Browser module | 47 KB, 22 KB gzipped | the `docker build` above, which also runs it in Node; `gzip -9` |

All of it was measured in Linux containers on an Apple M4 Max that was busy with other builds.

The worst case for the memory is a trip that starts without a gateway while 19,999 frames of the last one still wait: one more,
and it would have been refused. The process then held 39,999 frames, stayed below its limit of 256 MiB, and started again with all of them.

The two models do not agree to the last digit, and should not: the reference uses Euler's method and this one the
midpoint rule. The test says how far apart they may be and why.

## HTTP

| | |
|---|---|
| `GET /v1/state` | homes, armed, frequency, clock, trip, faults, streams, how far the physics is behind |
| `POST /v1/trips` `{"case":"B","speed":1}` | starts a run of 150 scenario seconds; the unit trips after five. 409 while one runs, or while two frames per home wait for the gateway. Speed 0.1 to 10 |
| `POST /v1/faults` | `{"lying_device":"home-00003","clock_skew_device":"home-00004","wrong_curve_share":0.2}`. What is left out is off. 409 during a run |

The evidence of a home holds one sample per second, and up to ten when the frequency moves. Integrate over `at_us`, not
over the number of samples.

## What it deliberately does not do

- Batteries do not recharge. A run takes about 0.03 kWh from a home of 10 kWh.
- One frequency for the whole island: no network, no voltage, no differences between homes.
- Between runs the grid rests at exactly 50 Hz. A run starts from rest and leaves nothing behind but the charge it used.
- No noise on meters. Device and meter differ only because the device counts whole watts.
- A second trip cannot start while one runs, and faults cannot change during a run: a run must be recomputable.
- It does not collect evidence without end. What the gateway has not confirmed waits in memory as well as on disk, so while it is
  away the homes hold the grid through one trip, and the next has to wait until their evidence is delivered.
