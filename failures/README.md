# failures

Eight ways to break a running Ballast on purpose, and for each one an assertion about what must still be true. The expected value
never comes from the service under test: it comes from the reference model, from a tariff written a second time, or from a second
reader of the same topic.

    ./ballast up
    python3 -I failures/run          # all eight, about eight minutes; writes reports/chaos.json
    python3 -I failures/run 3 7      # only these; writes nothing

Needs Docker and Python 3.11 or newer. `BALLAST_PROJECT` and `BALLAST_PORTS` choose the stack. **The run kills containers, empties
two databases and empties the live telemetry topic of that stack.** Do not point it at one whose history you want to keep.

| | What we break | What must hold | What we saw |
|---|---|---|---|
| 1 | Kafka, the gateway and dispatch are stopped before the unit trips | The homes hold the frequency alone, and each is paid once | SEEN1 |
| 2 | The dispatch leader is killed between its orders and their answers, and again inside the transaction that settles an event | One successor; no home is ever ordered to give two powers; all orders together never pass what was sold; one manifest | SEEN2 |
| 3 | Kafka is killed while the event is open, and again when the homes hand in their evidence | One message of each home and each meter, one event, everybody paid once | SEEN3 |
| 4 | Every live reading comes late by up to 0.9 s, and once more up to 20 s later | The same event as without it, equal in every field | SEEN4 |
| 5 | Pulse and the ledger are frozen from just after the trip until the evidence is in | Homes and dispatch do not notice; both catch up to the same result | SEEN5 |
| 6 | One home signs for half as much again as it delivered | It is named and not paid; the others are | SEEN6 |
| 7 | One home's clock is 30 s ahead | The event keeps its time, and the home earns what the others earn | SEEN7 |
| 8 | The ledger loses its database | It reads the topics again and every balance is the same | SEEN8 |

Every comparison with both values is in [`reports/chaos.json`](../reports/chaos.json), which only a full run writes.

## How it works

[`run`](run) uses nothing but Python's standard library and Docker. [`cases.py`](cases.py) is the eight stories.
[`stack.py`](stack.py) finds the containers by project and service name and asks the services over HTTP. [`probe.py`](probe.py)
runs in a container inside the network of the stack, because it needs a Kafka client.

Four expectations are worked out in [`expected.py`](expected.py):

- **The fall** comes from [`conformance/reference/island.py`](../conformance/reference/island.py): the frequency at every moment, and the joules one home owes.
- **The name of the event** comes from a second detector. The live path may lose readings, so the model cannot know in which second the homes
  were *heard* to be in trouble. The second detector reads the whole topic at once, after the fact, and must find the event that pulse found.
- **The money** comes from a second tariff, written from the table in the ledger's README. [`test_expected.py`](test_expected.py) holds it
  against the worked example there: `python3 -I failures/test_expected.py`.
- **The books** are read twice: from the ledger's API, and from `ledger.postings.v1` as somebody would who keeps only the first posting of each id.

## Why each one holds

**1. The cloud is dead.** An armed home needs nobody: it holds a signed order on disk and follows the frequency it measures
([`world.rs`](../services/edge/crates/edge/src/world.rs)). Its evidence stays in its outbox until the gateway confirms Kafka's answer
([`keeper.rs`](../services/edge/crates/edge/src/keeper.rs)). Pulse did not hear the beginning, so it opens the event late. The money does
not depend on that, because the evidence covers the whole fall. **It does depend on pulse hearing the end of it**: see below.

**2. The leader is killed.** Every transaction of dispatch first renews the lease for its own epoch, and orders and verdicts leave only through
an outbox written in the same transaction ([`Database.kt`](../services/dispatch/src/main/kotlin/Database.kt)). So a half-done step
does not exist. An award is armed once in its life, so this half runs on a second, smaller stack with 2,000 homes
([`side.yaml`](side.yaml)). To strike in the middle and not near it, we freeze the gateway, so that no order can be answered, and
later lock the table of manifests, so that the leader stops inside its transaction.

**3. Kafka is killed.** Nobody treats a message as sent before Kafka has confirmed it, and everybody remembers what it has read in the
same transaction as what followed from it, or can bear to read it again. Kafka's own files survive; this is a crash, not a lost disk.

**4. Live telemetry is disturbed.** Pulse cuts time by what the homes say and not by when it arrives, waits one second for stragglers, and
takes the higher sequence number of two readings ([`frontier.ex`](../services/pulse/lib/pulse/frontier.ex)). We record one run, empty
the topic, write the readings back in order, and then shuffled and doubled. Each time a pulse without a memory reads them.

**5. Slow consumers.** The homes and dispatch wait for neither. Kafka keeps what was not read, and both continue from the place
that belongs to what they had stored.

**6. A home lies.** The meter has its own key, so a home cannot sign for it
([`Verdict.kt`](../services/dispatch/src/main/kotlin/Verdict.kt)). The value of what the meter saw goes to `held:<device>`
([`Tariff.java`](../services/ledger/src/main/java/io/vanja/ballast/ledger/domain/Tariff.java)).

**7. A wrong clock.** One event time is the median of the homes, so one clock does not move it. Its evidence is dated 30 s after its
meter, but it still overlaps the event, so dispatch uses it: what was owed follows from the samples in it, and what is paid from the lower of
evidence and meter ([`Settlement.kt`](../services/dispatch/src/main/kotlin/Settlement.kt)). The date itself is stored and not corrected.

**8. The ledger is rebuilt.** It does not remember what it did. It works out what the books should say from the facts it holds
([`Ledger.java`](../services/ledger/src/main/java/io/vanja/ballast/ledger/domain/Ledger.java)), and the id of an entry follows from its content
([`Entry.java`](../services/ledger/src/main/java/io/vanja/ballast/ledger/domain/Entry.java)). **Emptying the database is not enough**: the
ledger keeps its place in Kafka, so the run also deletes its consumer group.

## Can they fail?

A test that cannot go red proves nothing. We took each protection away once, or changed the world behind the back of the case. None of this is
in the code.

| | What we changed | What went red |
|---|---|---|
| 1 | The unit trips while no home helps (`case` A instead of B) | RED1 |
| 2 | Somebody orders one home to give another power, while the leader changes | RED2A |
| 2 | The second dispatch has a database of its own, and so a lease of its own | RED2B |
| 3 | The evidence of one home is written to Kafka once more, with a new message id | RED3 |
| 4 | Readings come up to 5 s late, and pulse waits one | RED4 |
| 5 | Kafka drops what pulse has not read when it wakes up | RED5 |
| 6 | The liar tells the truth | RED6 |
| 7 | The clock is right | RED7 |
| 8 | The ledger keeps its place in Kafka while its database is emptied | RED8 |

The fourth stayed green at first. We had written the readings back in one burst, pulse read them as one batch, and inside a batch the order does
not matter. Now they are told at the pace of a run.

## What this does not cover

- **A cloud that is away for the whole fall.** Then nobody is paid. Only pulse names events, and it hears only the live path, so
  a fall that is over before Kafka is back never becomes an event. The signed evidence of all homes arrives, and dispatch keeps it, but settles nothing
  and says nothing. With the trip of these cases that takes an outage until 36 s after it. Case 1 brings the cloud back after seven seconds, and is red on a
  machine on which Kafka needs too long to start.
- **A lost disk.** There is one Kafka broker and one PostgreSQL. Here they crash and come back with their files.
- **A clock that is wrong by more than the event is long.** Its evidence would not overlap the event, and the home would count as absent. The simulator
  offers 30 s and nothing else.
- **Two liars, or a lying meter.** Pulse needs most homes to be honest, and dispatch needs an honest meter.
- **The live path under load.** It may lose readings by design. After Kafka was away, the gateway asks the homes to speak less often, and
  50 homes in fast motion are then too few for pulse for up to a minute. The cases run at three times life or slower, and restart the simulator after an
  outage.
- **The other databases.** Only the ledger's is thrown away. Pulse loses its own in case 4, but only as a means.
- **The members' pages, the copilot and the control room.** Nothing here looks at them.
