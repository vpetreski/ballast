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
stretches the time between two readings of a home; the stretch halves every ten seconds.
**Everything else** is offered again until the gateway names its id in `Durable`, across reconnects and restarts.

## The hard part: a simulator that can be killed

The world changes a thousand times a second and must never wait for a disk. Yet a home that was killed in the middle of a trip
must still tell the whole trip, once.

So the disk does not hold the world. It holds the few things the world follows from: the trip, the orders, the faults
and the charge of each battery. One thread, the [keeper](crates/edge/src/keeper.rs), writes them in batches, and only after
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
KAFKA_BROKERS=localhost:7492 cargo test -p edge -- --ignored       # the clock, against a real Kafka
cargo clippy --all-targets -- -D warnings && cargo fmt --check && cargo deny check
cargo bench -p island-core          # the cost of one step
```

The browser module, from the repository root:
`docker build -f services/edge/Dockerfile --target wasm --output services/edge/pkg .`

| Number | Value | Command |
|---|---|---|
| One step with 10,000 homes, in the closed loop | 29 µs (27 to 31) | `cargo bench -p island-core` |
| So at speed 1, of one core | 3 % | the same, times 1000 steps per second |
| Allowed distance to the Python reference, cases A, B and C | 2 mHz, 0.2 MW | `cargo test -p island-core --test conformance` |
| Browser module | 47 KB, 22 KB gzipped | the `docker build` above, which also runs it in Node; `gzip -9` |

The step cost was measured in a Linux container on an Apple M4 Max that was busy with other builds.

The two models do not agree to the last digit, and should not: the reference uses Euler's method and this one the
midpoint rule. The test says how far apart they may be and why.

## HTTP

| | |
|---|---|
| `GET /v1/state` | homes, armed, frequency, clock, trip, faults, streams, how far the physics is behind |
| `POST /v1/trips` `{"case":"B","speed":1}` | starts a run of 150 scenario seconds; the unit trips after five. 409 while one runs. Speed 0.1 to 10 |
| `POST /v1/faults` | `{"lying_device":"home-00003","clock_skew_device":"home-00004","wrong_curve_share":0.2}`. What is left out is off. 409 during a run |

The evidence of a home holds one sample per second, and up to ten when the frequency moves. Integrate over `at_us`, not
over the number of samples.

## What it deliberately does not do

- Batteries do not recharge. A run takes about 0.03 kWh from a home of 10 kWh.
- One frequency for the whole island: no network, no voltage, no differences between homes.
- Between runs the grid rests at exactly 50 Hz. A run starts from rest and leaves nothing behind but the charge it used.
- No noise on meters. Device and meter differ only because the device counts whole watts.
- A second trip cannot start while one runs, and faults cannot change during a run: a run must be recomputable.
