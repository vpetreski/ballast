# System design

How Ballast is put together, why, how large it can get, and what breaks first. Ten minutes to read.

Every number here carries one of three labels. **Measured**: a command in the named README produced it, on one laptop. **Simulated**: a result of the
physics model. **Estimated**: arithmetic from measured numbers, with the arithmetic shown. An estimate is a reason to measure and not a promise.

## 1. The problem

An island uses 400 MW. Its largest power unit makes 60 of them, and it can fail at any moment. Then the frequency of the grid falls, and below
48.8 Hz relays cut customers off to save the rest. Conventional power plants need many seconds to open up. The island has little more than one.

Ten thousand homes have a battery. Together they could fill the gap in a fraction of a second. For that somebody has to know how much they can
promise, sell it, tell each home its share, find out afterwards who kept the promise, and pay.

**What has to be true**

| | Requirement | How it is checked |
|---|---|---|
| R1 | No customer is cut off when the largest unit fails | simulated: [`reports/sweep.json`](../reports/sweep.json) |
| R2 | R1 holds with every cloud service switched off at the moment of the failure | a failure test on the running system |
| R3 | The homes together never give more than was sold, plus 5 % | model checked in [`spec/`](../spec), property tests |
| R4 | A home is paid exactly once for what its meter confirms, whatever crashes | property tests and kill tests |
| R5 | A family always keeps a fifth of its battery | arming rule in `dispatch` and `forecast` |
| R6 | An operator sees an event within two seconds and can ask why it went the way it did | measured in [`pulse`](../services/pulse/README.md) |
| R7 | No change to how the homes behave without a person who is signed in | [`copilot`](../services/copilot/README.md#who-can-do-what) |

**What it does not try to do:** voltage, power lines, trading energy, real devices, real money.

## 2. The clock picks the architecture

The decisive question for each task is not how much data it has but how long it may take. That places the task.

| Time | Task | Where | If the network is gone |
|---|---|---|---|
| 0.1 s | feel the frequency and act | in the home | nothing changes |
| 1 s | show what the grid does, notice an event | `gateway`, `pulse` | the screen is blind, the homes go on |
| 10 s | arm the homes, replace one that refuses | `dispatch` | homes keep the order they have until it expires |
| minutes | collect evidence, compare it with the meter | `dispatch` | evidence waits on the home's disk |
| hours | forecast, sell, pay, explain | `forecast`, `market`, `ledger`, `copilot` | it happens later |

From top to bottom, each row may depend on the rows above it and never the other way round. That is why R2 can hold: the first row needs nobody.

## 3. The parts

```mermaid
flowchart TB
  subgraph homes["the homes (simulated)"]
    E["<b>edge</b> · Rust<br/>physics, batteries, signed evidence"]
  end
  subgraph plan["hours: plan and sell"]
    F["<b>forecast</b> · Python<br/>what is there nine times in ten"]
    M["<b>market</b> · C#<br/>auction, one award per period"]
  end
  subgraph act["seconds: arm and watch"]
    G["<b>gateway</b> · Go<br/>one stream per hundred homes"]
    D["<b>dispatch</b> · Kotlin<br/>orders, verdicts"]
    P["<b>pulse</b> · Elixir<br/>live picture, names the event"]
  end
  subgraph after["afterwards: pay and explain"]
    L["<b>ledger</b> · Java<br/>double-entry books"]
    B["<b>members</b> · Ruby<br/>one home's statement"]
    C["<b>copilot</b> · Python<br/>proved sentences, one proposal"]
  end
  R["<b>control-room</b> · TypeScript<br/>all of it on one page"]
  E <== "mutual TLS" ==> G
  G -- "state, evidence, meters" --> K[(Kafka)]
  K -- "homes" --> F -- "P10" --> M -- "award" --> D
  D -- "signed orders" --> K
  K -- "readings" --> P -- "event" --> D
  D -- "verdicts, manifest" --> L -- "postings" --> B
  D -- "verdicts" --> C -- "approved change" --> D
  P & D & M & L & B & C -. "HTTP, read only" .-> R
```

Arrows between services are Kafka topics; [the list](topics.md) is generated from the contracts. The control room only asks,
with two exceptions: anybody at the page can fail the power station, and somebody who has signed in can decide about a proposal.

## 4. One evening, step by step

```mermaid
sequenceDiagram
  autonumber
  participant H as 10,000 homes
  participant C as gateway, Kafka
  participant D as dispatch
  participant P as pulse
  participant L as ledger
  Note over H,L: hours before
  D->>H: a signed order: give this much at this frequency, until then
  H->>H: check it, store it on disk
  H->>D: accepted
  Note over H: the unit fails
  H->>H: feel the fall, follow the curve (0.1 s)
  H--)C: live readings, dropped if there is no room
  C--)P: readings
  P->>D: the event: its id, when it began and ended
  Note over H,L: a minute later
  H->>C: signed evidence, kept until confirmed
  C-->>H: Kafka has it, you may delete it
  C->>D: evidence, and the independent meter
  D->>D: does the meter agree? was it enough?
  D->>L: one verdict per home, then a manifest with count, sum and hash
  L->>L: does the manifest match? then pay, once
```

Steps 4 and 5 are the whole idea. No arrow leaves the home before it has acted.

## 5. Who owns what

Each fact has one owner. Everybody else has a copy and knows it.

| Fact | Owner | Kept in | If it is lost |
|---|---|---|---|
| what a home did | the home | its own disk, then Kafka for 90 days | cannot be made again |
| the order a home obeys | `dispatch` | PostgreSQL, and the home's disk | homes keep their copy |
| history of the grid, names of events | `pulse` | PostgreSQL, 24 hours of island time | read again from Kafka, for an hour back |
| awards and prices | `market` | PostgreSQL | Kafka has the awards for 90 days |
| who was paid what | `ledger` | PostgreSQL | rebuilt from Kafka, with the same ids |
| statements | `members` | PostgreSQL | rebuilt from Kafka |
| explanations and decisions | `copilot` | PostgreSQL, then Kafka for 90 days | `copilot` goes on with the next event; nothing is explained or decided twice |

**Consistency.** Inside a service, transactions. Between services, each fact arrives at least once and in order per key, and every reader is built so that
hearing it twice changes nothing. Nothing is paid on a list that may be incomplete: the manifest says how many verdicts there are.

## 6. How it fails

| What dies | What people notice | What saves it |
|---|---|---|
| the internet, during an event | the screen stops | homes act alone, evidence waits; [`pulse`](../services/pulse/README.md#an-event-that-nobody-heard) names the event from it later |
| the leader of `dispatch` | nothing, for the length of a lease | [fence, outbox, newest order wins](adr/0005-fenced-orders.md) |
| Kafka | no new orders, no payment, no picture | armed homes go on; evidence stays in the homes, outboxes stay full; events are named and paid afterwards |
| PostgreSQL | no decisions at all | armed homes go on until their order expires |
| `pulse` | no event, so no settlement yet | it continues from a checkpoint that lies behind on purpose |
| `ledger` | statements are late | it reads on; with an empty database, from the beginning |
| `forecast`, `market` | the next period is not sold | the present one goes on |
| `copilot` | no explanation | nobody waits for it |
| a home | its share is missing | its share moves to others while arming; during an event nothing replaces it |

The last row is the reason for selling the P10 and not the average: [0008](adr/0008-sell-the-p10.md).

## 7. How large can it get

Measured with 10,000 homes on one laptop; each README has the command and the conditions.

| Path | Measured | What grows |
|---|---|---|
| live readings through `pulse` | 10,000 a second for 22 % of one core | with homes |
| evidence of all homes at one moment, home to confirmed | 109 ms | with homes |
| an award until every home has its order | 7.4 s | with homes, one writer |
| evidence of a one-minute event until the manifest | 13 s | with homes, one writer |
| a new `gateway` reading seven days of orders | 420,000 in 2.2 s | with homes × orders |
| one step of the physics | 29 µs, a thousand steps a second | with homes |

**A hundred times more: a million homes.** Estimated by multiplying, which is kind, because nothing real grows that evenly:

| Path | × 100 | Verdict | What I would change |
|---|---|---|---|
| live readings | 22 cores | works, wasteful | let each concentrator send one summary per second; the screen needs medians and not homes |
| arming | 12 minutes | **breaks first** | one leader per district: the lease becomes one row per district, and the fence stays as it is |
| settlement | 22 minutes | too slow for the next period | the same split; the manifest is then a list of manifests |
| start of a `gateway` | 3.7 minutes | not acceptable | a compacted topic that holds only the newest order of each home |
| Kafka | 2.5 GB of evidence per event before compression (150 samples of 15 bytes, and a signature) | works | more partitions, three brokers |
| the homes in an emergency | unchanged | works | nothing: they do not talk to anybody |

The last row is the benefit of the design in one line. What must work at the worst moment does not get slower with size.

## 8. What I would do before real homes

In this order, because each protects people from the next one:

1. **Limits in the device, below the software.** Ten thousand batteries that obey one key are a weapon. A certified inverter must refuse a dangerous curve whoever signed it.
2. **Keys.** One per concentrator, a signing key in hardware, rotation that was practised. The [threat model](threat-model.md) has the list.
3. **Start small.** One street, then one district, with the power sold growing only as fast as the measured promise is kept.
4. **Real data** for the forecast. The present one learned from an invented year.
5. **A second broker, a second database, another building.** Then a restore from backup, by somebody who did not write it.
6. **Certification** as a provider of reserve. Its tests replace the ones in this repository.
