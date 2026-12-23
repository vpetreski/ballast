# pulse

Listens to every home once a second, says what the grid is doing right now, and gives a fall in frequency its name. Whoever asks later
gets the same numbers with the same fingerprint.

## Why Elixir

The work is many small independent things that must not take each other down: twenty districts, a stream per browser, a consumer, a sender. On
the BEAM each is a process with its own memory, and a supervisor says what happens when one dies. That is not a pattern here but the
language's ordinary way to write a program. The rules themselves (`Detector`, `Frontier`, `Positions`) are pure functions and would look much the same elsewhere.

There is no Phoenix. Five routes need a router (Plug) and a server (Bandit), and nothing here would use the rest.

## How it works

```mermaid
flowchart LR
  T[telemetry.readings.v1] --> P[Pipeline<br/>Broadway]
  P -- "readings" --> D1[District 00] & D2[District ...] & D3[District 19]
  P -- "how far each partition is" --> G[Grid<br/>one process]
  G -- "this moment is over" --> D1 & D2 & D3
  G -- "one transaction: history, event,<br/>outbox, checkpoint" --> DB[(PostgreSQL)]
  DB --> O[Outbox] --> E[grid.events.v1]
  G --> L[Live<br/>the newest picture]
  L --> H[HTTP: grid, stream]
  DB --> Q[HTTP: events, query]
  V[device.evidence.v1] --> S[Hindsight] -- "events nobody heard live" --> DB
```

1. **Hear.** A batch from one partition goes to the districts, then the grid process learns about it. Both calls wait for an answer, so a busy
   grid slows the reading of Kafka and no mailbox grows. Of two readings of one home the higher sequence number wins, whichever came first.
2. **Decide what is over.** `Frontier` says up to which scenario time everything has arrived. One more second is granted to stragglers.
3. **Look.** `Detector` takes the median frequency of the homes in each tenth of a second, in order.
4. **Store.** When a scenario second is over, or an event opens or closes, one transaction holds everything that follows from it, and the place in Kafka to continue from.
5. **Tell.** The outbox sends the event and deletes it when Kafka has confirmed it.
6. **Look back.** What the live path lost comes later, in the evidence of the homes: see [below](#an-event-that-nobody-heard).

| When this dies | this starts again | because |
|---|---|---|
| a district | that district, empty | its homes report again within a second; the others keep theirs |
| the pipeline or the outbox | itself | the grid knows where to continue, the database knows what is unsent |
| what reads the evidence | itself | Kafka knows what was stored, and the database keeps it for a day |
| the grid process | grid, districts and pipeline | what they held together is read again from the last checkpoint |
| the database connection | all of the above | pulse is off duty until it holds its lock again; HTTP says 503, and open streams end |

**A process per district, not per home.** A district is something that can fail alone and be asked alone. Ten thousand processes per home would
be easy to write and pure decoration: each would hold one record, none would ever fail by itself, and every question would need all of them.

**One pulse is on duty.** A second instance waits for a lock in PostgreSQL that lives exactly as long as the connection of its owner. Two at
once would share the partitions, and each would store a history of half the homes. A dead one can do the same harm: Kafka counts it until its
session ends, and gave half of the partitions to a pulse that was killed while it joined. So every pulse joins under the same name
([`kafka.ex`](lib/pulse/kafka.ex)), and the successor gets the place of the one before at once.

## The hard part: one name for one event

Dispatch settles money against the event's id, and the id contains the scenario second in which the event opened. So "the first moment below
49.8 Hz" must come out the same for every order of arrival, after every crash, and in spite of homes that lie. Three things make it so.

- **A look is a median** ([`detector.ex`](lib/pulse/detector.ex)). The readings of one tenth of a second are one vote per home, and the middle one counts. As long as
  most homes measure well, the others change nothing. A look needs five homes, so two broken sensors never decide; with fewer, the next slots are added.
- **Time is what most homes say** ([`frontier.ex`](lib/pulse/frontier.ex)). Closing a moment by the newest timestamp would let one home with a fast clock close moments that
  nobody else has reached. A partition is as far as the median of its homes. The grid is as far as its slowest partition, because Kafka keeps no order between partitions
  and one of them may be minutes ahead while pulse catches up. No wall clock takes part, so scenario time may run at any speed. The wall clock
  decides one thing: a partition is not waited for when it is silent for five seconds while others speak. A silence of all does not count: after a
  start, or when Kafka was away, the first partition to speak must not close what the others have yet to say.
- **The checkpoint is behind, on purpose** ([`positions.ex`](lib/pulse/positions.ex)). Readings of an open second exist only in memory. So the place to continue is not
  after the last message read but at the first message of the oldest open second, stored in the same transaction as the results. The offsets
  committed to Kafka only serve to watch the lag.

`GridTest` runs the real processes against random falls: readings delayed by up to a second, repeated, up to four in ten lost, one home
reporting nonsense and one half a minute ahead. The event is equal in every field. A second property kills the grid and all districts up to five
times at random moments and compares the whole history.

What no detector can promise: if the crossing falls into the last tenth of a second *and* another set of readings arrives, the median may cross
in the next second, and the id is another one. A replay reads the same readings, so it gives the same id.

An event closes with the first look after ten calm seconds above 49.9 Hz. Calm must be seen: after more than two seconds without a look the count starts again.
If nobody was heard for more than 30 seconds and the grid is calm afterwards, the event closes with the last look before the silence. It must not claim a time in which
another one may have happened.

## An event that nobody heard

The live path may lose everything, for example while Kafka is away. If the frequency falls and recovers in that time, no reading tells of it. The homes acted all the same,
and their signed evidence arrives later. Without an event `dispatch` could not pay for it. So pulse reads the evidence too ([`hindsight.ex`](lib/pulse/hindsight.ex),
[`evidence.ex`](lib/pulse/evidence.ex)):

1. **Only what was missed.** Evidence for seconds that pulse heard completely is dropped at once. The rest is kept in the database for a day.
2. **Not in a hurry.** When no more evidence has arrived for 15 seconds, or after a minute at most, the same `Detector` looks at the samples.
3. **What was heard live wins.** Pulse waits until the live readings have passed the end of the fall. It names the event only if it has no event at that time, and only if it was deaf
   when the event began: in that second, or the one before or after it.
4. **The same name.** The id follows from the second of the opening, as always. A replay or a second instance finds the event already there.

**What it takes to be believed.** Pulse checks the signature of every piece against the public keys of the homes. All homes measure one grid, so real evidence of a fall begins
everywhere in the same moment. Pulse uses only evidence that began within about a second of that of a tenth of all homes, and of at least five. Then the median decides, as always. A home that lies or
has a wrong clock is left out. To invent an event somebody needs the keys of a tenth of the homes, and a time in which pulse was deaf. Even then `dispatch` pays a home only what
its own meter confirms, with another key.

**Memory.** All samples of ten thousand homes do not fit into the memory of this container. Of those that began in the same second, 200 homes speak for the rest, and a hash chooses them.

## HTTP

Port 7440. Times are microseconds of scenario time, frequencies microhertz.

`GET /v1/grid` is the newest picture. `GET /v1/grid/stream` sends the same object as server-sent events (`data: {...}`, no event name), when it has changed, at
most ten times a second:

```json
{
  "at_us": 9300000,
  "frequency_uhz": 49412345,
  "homes_power_w": 31250000,
  "reporting": 10000,
  "event": {
    "event_id": "d2047b8d40e36d40",
    "phase": "OPENED",
    "opened_at_us": 5200000,
    "closed_at_us": null,
    "nadir_uhz": 49398765,
    "nadir_at_us": 8700000
  }
}
```

- `frequency_uhz` is the median of the tenth of a second that begins at `at_us`. `reporting` counts the homes heard in the last five seconds, and `homes_power_w` adds up their newest power; positive exports to the grid.
- `event` is the newest event: `phase` is `OPENED` while it lasts and `CLOSED` afterwards, until the next one. It is `null` before the first.
- Before the first reading, and off duty, `/v1/grid` answers 503, and a new stream is open and silent. A stream with nothing new sends a comment every 15 seconds.
- A stream that has shown a picture ends when pulse goes off duty, because that picture is no longer true. `EventSource` comes back by itself and gets the next one.
- A browser that reads slowly misses pictures and gets the newest. One that reads nothing for ten seconds is disconnected; `EventSource` comes back by itself.

`GET /v1/events` lists the 100 newest events: the fields above and `rocof_uhz_per_s`, the steepest fall over half a second.

`GET /healthz` is 200 on duty and 503 while waiting. Pages from `CONTROL_ROOM_ORIGINS` may read all of this; other pages may not.

### Questions about the past

`GET /v1/telemetry/query?scope=grid&metric=frequency_min_uhz&from_us=0&to_us=60000000&step=10`

| Parameter | Values |
|---|---|
| `scope` | `grid`, or `district-00` to `district-19` |
| `metric` | `frequency_median_uhz`, `frequency_min_uhz`, `frequency_max_uhz`, `homes_power_w` (sum over homes), `reporting` (homes) |
| `from_us`, `to_us` | whole steps; `to_us` is excluded; at most 3,600 steps |
| `step` | 1, 10 or 60 seconds. A step holds the minimum of minima, the maximum of maxima, and otherwise the lower median of its seconds |

```json
{"query_id": "/v1/telemetry/query?scope=grid&...&step=10", "rows": [[0, 50000000], [10000000, 49412000]], "result_sha256": "..."}
```

The answer never changes. A stored second is never written again, time that is not over is refused (409), and so is time no longer stored (410). `query_id`
is the question itself in its only spelling: ask that path and compare the hash. The hash covers the `query_id` and one line `at_us:value` per
row, each line ending in a line feed:

    printf '%s\n' '/v1/telemetry/query?q' 0:50000000 10000000:49412000 | sha256sum

History is one row per scenario second for the grid and for each district, kept for 24 hours of scenario time. Raw readings are not stored. Minimum and
maximum are what homes *said*, the broken ones included. A second is what had arrived when it closed: homes that were too late are missing from `reporting`.

## Run and test only this module

Everything runs in containers. From the repository root, with Docker only:

```sh
docker run --name ballast-pulse-dev --detach --volume "$PWD":/ballast --volume "$PWD/scenario":/scenario:ro --workdir /ballast/services/pulse elixir:1.20.5-otp-29-slim sleep infinity
docker exec ballast-pulse-dev sh -c 'apt-get update && apt-get install -y --no-install-recommends ca-certificates git cmake make g++ && mix local.hex --force && mix local.rebar --force && mix deps.get'
docker exec ballast-pulse-dev mix test                      # rules, properties, HTTP: no Kafka, no database

export BALLAST_PORTS=175
docker compose --project-name ballast-pulse-dev up --detach --wait kafka postgres
docker compose --project-name ballast-pulse-dev run --rm topics
docker network connect ballast-pulse-dev_default ballast-pulse-dev
docker compose --project-name ballast-pulse-dev exec postgres createdb --username postgres --owner pulse pulse_test
docker exec --env-file .env ballast-pulse-dev mix check
```

`mix check` is the formatter, Credo, Dialyzer and all tests, with the real Kafka and PostgreSQL, in topics and a database of their own. `./ballast up` once writes `.env`.

| Claim | Test |
|---|---|
| Same event for any order, repetition, loss and two broken homes | `test/pulse/grid_test.exs`, property 1 |
| Same history after up to five crashes at random moments | `test/pulse/grid_test.exs`, property 2 |
| `kill -9` in the middle of an event: nothing lost, nothing told twice under another name | `test/integration/pulse_test.exs` |
| `kill -9` while all homes go on talking: every home is in every second of the history | `test/integration/pulse_test.exs` |
| `kill -9` twice, before Kafka has noticed the first: no partition goes to the dead | `test/integration/pulse_test.exs` |
| Off duty there is no picture, and open streams end | `test/integration/pulse_test.exs` |
| Its database is lost: it reads what Kafka still has, and tells the same event | `test/integration/pulse_test.exs` |
| A second instance waits, and takes over | `test/integration/pulse_test.exs` |
| The database goes away in the middle of an event | `test/integration/pulse_test.exs` |
| A crashed district comes back, the others keep their homes | `test/integration/pulse_test.exs` |
| A browser that stops reading costs no memory | `test/pulse/http_test.exs` |
| Evidence gives each event the name it would have had live, in any order, with homes missing and too few liars to count | `test/pulse/evidence_test.exs` |
| Two failures in one silence, a `kill -9` before they are named, homes that come back later: two events | `test/integration/evidence_test.exs` |
| Heard in part: one event, not two. Heard completely: the evidence changes nothing | `test/integration/evidence_test.exs` |
| The gateway or Kafka is away while the unit trips: one event, every home judged and paid, the books at zero | `./ballast up`, then `python3 -I skeleton/outage.py gateway` or `kafka` |
| Metrics, logs and traces arrive over OTLP | `test/integration/telemetry_test.exs` |

### Measured

2026-12-22, Docker Desktop with 16 processors and 8 GB on an Apple M4 Max that was busy with other work. 10,000 homes, one reading a second each for 300 seconds, a unit trips in the middle:

```sh
docker compose --project-name ballast-pulse-dev -f compose.yaml -f services/pulse/compose.yaml up --build --detach pulse
docker exec ballast-pulse-dev mix run --no-start bench/load.exs 300 10000
docker exec ballast-pulse-dev-pulse-1 cat /sys/fs/cgroup/cpu.stat /sys/fs/cgroup/memory.peak
docker compose --project-name ballast-pulse-dev exec postgres psql -U postgres pulse -c "select min(reporting), count(*) from seconds where scope = 'grid' and at_us between 2000000 and 290000000"
```

| | |
|---|---|
| Readings | 3,000,000 in 300 s, the sender at most 0.28 s behind |
| Processor time | 65.9 s including the start, which is 22 % of one core or 22 µs per reading |
| Memory | 325 MB at most, of the 400 MiB (419 MB) allowed |
| Lag | 8,000 readings right after the last one (offsets are committed once a second), 0 three seconds later |
| History | 289 seconds checked, 10,000 homes in every one |
| From the first low reading in Kafka to `OPENED` in Kafka | 1.63 s |

Where the 1.63 s go: one second is granted to stragglers, and half a second is there because the grid's clock is the median home, which last
spoke half a second ago. Both are scenario time, so at ten times the speed they shrink to a tenth. No home waits for any of this: each reacts to
the frequency it measures itself.

## What it deliberately does not do

- **Settle anything.** The live path loses readings by design. Money follows the signed evidence, in dispatch.
- **Work with fewer than five homes.** They could not outvote two broken sensors. That holds for evidence too.
- **Fill the history from evidence.** A stored answer never changes. The seconds that nobody heard stay empty, also during an event that was named later.
- **Tell two failures apart when it wakes up in the second.** If it heard the first one begin, was deaf, and hears the frequency still low, it takes that for the same event.
- **Look back further than its history,** which is 24 hours. Before that it does not know what it missed.
- **Name an old silence again after its database is lost.** Kafka remembers that the evidence was read. What was named before is in `grid.events.v1`, and dispatch has it.
- **Name the broken sensor.** The median ignores it. Saying which home lies needs its independent meter, which dispatch has.
- **Go back.** If scenario time starts again at zero while the database remembers a later time, everything counts as late. `./ballast down` clears both.
- **Trace readings.** An event begins a trace and sends it along; ten thousand spans a second would tell nobody anything.
- **Alert on frequency that is too high.** The contract has one kind of event.
