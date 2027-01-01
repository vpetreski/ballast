# dispatch

Dispatch turns one sold award into one signed order per home, and keeps the award covered when homes refuse, break or fall
silent. After a grid event it compares each home's signed evidence with its independent meter, and publishes one verdict per
home and one manifest.

## Why Kotlin

The heart of this service is a state machine that must be easy to compare with a formal model. Immutable data classes with
`copy`, persistent collections and null safety let `Saga.kt` read almost line for line like `spec/Dispatch.tla`. Around it, the
JVM brings Kafka's own client, a mature PostgreSQL driver and Ed25519 in the standard library.

## How it works

```mermaid
flowchart LR
    kafka1[(Kafka: awards, device state, acks,<br>events, evidence, meters, decisions)] --> step
    subgraph leader [the instance that holds the lease]
        step[one step:<br>read, decide, write] --> relay[relay]
    end
    step -- "one transaction: lease renewal, input offsets,<br>shares, orders, verdicts, outbox" --> pg[(PostgreSQL)]
    pg --> relay
    relay --> kafka2[(Kafka: signed orders,<br>verdicts, manifest)]
    standby[the other instance] -. "takes the lease when it runs out" .-> pg
```

| File | What it holds |
|---|---|
| `Saga.kt` | the award's state machine: pure, no clock, no I/O |
| `Arming.kt` | the allocation snapshot, deadlines, tables and signed orders around the saga |
| `Verdict.kt` | what a home owed, and the four verdicts: pure |
| `Settlement.kt` | which evidence belongs to which event, exactly one verdict, the manifest |
| `Database.kt` | the lease and its fence |
| `Kafka.kt` | inputs whose offsets live in PostgreSQL, the outbox, its relay |
| `Leader.kt`, `Main.kt` | one step after another; any failure throws the leader away and starts from the database |

**Arming.** Eligible homes are healthy and can give full power for 15 minutes without touching the household's floor. They get
equal shares. An order that nobody answers is repeated after 5 and 15 seconds and withdrawn after 35: the home is ordered back to
what it last confirmed, and its share moves to the homes with the most room. Once it answers that, it may be asked again. A home that
refuses more, or reports a fault, stays out until the next award.

**Silence says little about a home.** The slow one may be dispatch itself, so nothing is withdrawn before every acknowledgement in
Kafka has been read. And the way to the homes may be broken: while more than half of them are silent, all are asked again every 20
seconds and nobody is given up. When the way is back, they are armed for the same award.

**Commitment.** An order whose fate is unknown counts as accepted. Everything that may be out there, added up, never passes a
ceiling fixed in the snapshot: the award plus 5 %, or the capacity of the snapshot if that is less. The 5 % lets a silent home's
share move at once. When a whole district falls silent, the 5 % is used up quickly, and further shares move only when an old
order is known to be dead: released, answered or expired. So homes that come back can never add up to a second award.

**The island clock.** Dispatch acts on the time that has certainly come. After a fast run, a clock that goes on at the old speed is
ahead of the island until the next anchor is here ([ADR 0003](../../docs/adr/0003-one-clock.md)). An award released too early would leave homes
uncovered, and an `ABSENT` too early is final. So during a fast run dispatch counts only real time, and catches up when the run ends. A
period that ends during such a run is therefore released late, at the latest when the run ends. A run slower than real time
can still put it ahead, by less than the delay of the anchor.

**Too few homes.** If the homes that qualify cannot cover the award, dispatch arms what there is. The manifest of every event
carries `armed_w`, the watts the homes had confirmed when the event opened, and the ledger pays standing ready for that figure
or for what was sold, whichever is less. No event, no manifest: then nobody is told how much was armed, and nothing is paid.

**Verdicts.** What a home owed is its own curve at the frequencies it recorded. Samples come at irregular moments, so this
integrates over time, with trapezoids between samples; the number of samples does not matter.

| Verdict | When | Paid |
|---|---|---|
| `DISPUTED` | evidence and meter differ by more than 2 % | nothing; the ledger sets money aside |
| `SHORT` | they agree, on more than 5 % less than was owed | what was proven |
| `DELIVERED` | they agree on enough | what was proven, at most 5 % above what was owed |
| `ABSENT` | evidence or meter is still missing 15 minutes (scenario time) after the event closed, or after dispatch heard of it if that was later | nothing |

The 15 minutes are well above the 30 seconds of calm after which a home closes its evidence. No tolerance is smaller than half a
second at the home's full power, since evidence may have only one sample a second. A home that never confirmed an order and sent
no evidence owed nothing and gets no verdict. Nor does a home whose meter ran once through two events: the reading is used for one
of them, and there is no second proof to miss. A verdict is final: what comes later goes to `set_aside`, with the reason.

An event closes early, before the 15 minutes, once every home that could have acted has its verdict and everything in Kafka about
evidence, meters and acknowledgements has been read.

**What a home can send.** Anything: a signature says who spoke, not that it makes sense. One message that fails the transaction
would come back for ever and stop dispatch for the whole island, and one verdict that the ledger refuses would leave an event
unpaid for everybody. So whatever cannot be true, such as a negative energy or a window that does not fit 64 bits, goes to `set_aside`.
`HostileHomesTest` lets eight homes sign absurd values through at least 30 awards, until every kind of verdict was seen, and has the ledger's own code settle every event.

**The curve.** An approved change from the operator shapes the next award that is planned, once; the one after it has the
standard curve again. Outside 10 to 50 mHz of deadband and 200 to 800 mHz to full power it is refused, whoever approved it.

## The hard part: a leader that does not know it was replaced

An instance can freeze for a minute, wake up and carry on as leader. Three things together make that harmless:

1. **Nothing it decides can be written.** Every transaction starts by renewing the lease *for the leader's own epoch*
   (`Term.write` in `Database.kt`). If another instance took over, no row matches and the transaction fails. If not, the row
   stays locked until the commit, so nobody can take over halfway. PostgreSQL ends a transaction that sleeps for longer than a
   lease, so a leader frozen inside one does not hold the lock forever.
2. **Orders leave only through the outbox.** A frozen relay may still publish orders that it had already read. A valid leader
   committed those, so its successor knows them and counts them as committed.
3. **Homes obey the highest `(epoch, version)` they ever accepted.** If the successor has ordered something newer and it was
   accepted, the late order is refused.

What this does not give:

- **A late order can still be accepted,** by a home that the new leader's order has not reached yet. That is safe, because the
  order is in the books, but it is not "the old leader's orders are dead".
- **PostgreSQL is the referee.** Without it nobody leads, and armed homes simply go on with the orders they hold. If it were
  restored from an old backup, epochs would repeat and homes would refuse the new orders until the epoch passes the old one.
- **It protects against confusion, not theft.** Both instances sign with the same key. Whoever has the key can sign any epoch.

`spec/Dispatch.tla` checks the protocol: homes, a network that loses, repeats and reorders, and leaders that crash or freeze. It
is exhaustive for three homes, two instances and one change of leader, not for larger islands. Two more things are checked with two
homes. When the period is over, every award is released. And if every home answers in the end, however late, and at most one of them
refuses or breaks, all that was sold is confirmed in the end, and stays so, also when the leader has lost patience with the first order
of each. Only this last check covers orders that are withdrawn because of silence. A home that is silent for ever is not covered: what
it may hold counts against the ceiling until the period ends. TLC also has to refute three broken versions of the model. One result surprised us: behind the database fence, the epoch inside the order is
redundant. The version alone is already safe, because every version comes from the same fenced rows. And the epoch at the home cannot
replace the fence, since a home that has heard nothing from the new leader has nothing to compare with. We keep both; the epoch still
protects homes if a version counter is ever wrong.

    $ spec/check.sh
    ok  Safety: the design holds
        291,506 distinct states
    ok  Liveness: when the period is over, every award is released
        40,189 distinct states
    ok  Arming: one home may refuse or break, all may be late, one leader may crash, and the award is still armed in the end
        118,247 distinct states
    ok  NoAnswers: without the answers of the homes, nothing is ever armed
        2,444 distinct states
    ok  NoFence: without the fence in the database, the homes together hold more than the ceiling
        415,666 distinct states
    ok  NoEpochAnywhere: without any epoch, a home obeys the old leader over the new one
        838 distinct states
    ok  NoEpochAtHome: behind the fence, the version alone already protects a home
        291,506 distinct states

(Shortened. The counts of `NoFence` and `NoEpochAnywhere` change from run to run, because TLC stops at the first violation.)

The Kotlin saga is tied to that model twice (`SagaTest.kt`). TLC exports 300 random paths (`spec/check.sh traces`); the saga
takes the same steps and must have the same books after each. That covers the saga's transitions, not the SQL around it. In the
other direction a property test lets the saga decide for itself against a random network and checks the same invariants.

## Run and test only this module

Everything, with real Kafka and PostgreSQL in containers (needs Docker and Java 25 or newer):

    cd services/dispatch && ./gradlew check

`StoryTest` runs two instances as real processes, kills them without warning, freezes each past its lease, and lets homes stay
silent, refuse, break, lie, deliver too little and go offline. At the end every order in the database has reached Kafka, every
home at work has exactly one verdict, and the manifest matches. Its second test arms and settles 10,000 homes:

    $ ./gradlew test --tests '*StoryTest' && grep -h 'ten thousand homes,' build/test-results/test/*StoryTest.xml
    ten thousand homes, first state sent to last state stored: 2031 ms
    ten thousand homes, award to every home ordered: 7370 ms
    ten thousand homes, last order to award armed: 148 ms
    ten thousand homes, evidence of a minute to the manifest: 12965 ms

One run on a laptop that was doing other work. It says that the size is no problem, not how fast the service can be.

In the platform: `./ballast up`, then `curl localhost:7430/v1/awards/award-1`.

## What it deliberately does not do

- **One award at a time.** A home holds one order, so the next award is planned when the previous one has ended. Homes are
  uncovered for as long as arming takes at each change of period.
- **It does not judge the frequency a home recorded.** A home that invents a calm frequency owes less, but it is also paid no
  more than its meter shows.
- **It does not split an event at the end of a period.** If the homes are cut off just then, their orders run out in the middle of the event
  and no new ones come. What is owed is still counted to the end of the evidence, so such a home is `SHORT` and pays for it.
- **It does not correct a verdict.** That would be a new message of its own kind, and nothing asks for it yet.
- **It does not take homes in after the snapshot,** not even one that recovers. The next award does.
- **It does not spread the reading of inputs over instances.** One leader reads everything; the second instance is there to
  take over, not to share the work.
