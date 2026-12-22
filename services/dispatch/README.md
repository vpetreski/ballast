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
equal shares. An order that nobody answers is repeated after 5 and 15 seconds and given up after 35. A home that refuses, falls
silent or reports a fault is ordered back to what it last confirmed, and its share moves to the homes with the most room.

**Commitment.** An order whose fate is unknown counts as accepted. Everything that may be out there, added up, never passes a
ceiling fixed in the snapshot: the award plus 5 %, or the capacity of the snapshot if that is less. The 5 % lets a silent home's
share move at once. When a whole district falls silent, the 5 % is used up quickly, and further shares move only when an old
order is known to be dead: released, answered or expired. So homes that come back can never add up to a second award.

**Verdicts.** What a home owed is its own curve at the frequencies it recorded, straight lines between samples.

| Verdict | When | Paid |
|---|---|---|
| `DISPUTED` | evidence and meter differ by more than 2 % | nothing |
| `SHORT` | they agree, on more than 5 % less than was owed | what was proven |
| `DELIVERED` | they agree on enough | what was proven, at most 5 % above what was owed |
| `ABSENT` | evidence or meter is still missing 15 minutes (scenario time) after the event closed | nothing |

No tolerance is smaller than half a second at the home's full power, since evidence has one sample a second. A home that never
confirmed an order and sent no evidence owed nothing and gets no verdict. A verdict is final: what comes later goes to
`set_aside`, with the reason.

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

`spec/Dispatch.tla` checks the protocol: homes, a network that loses, repeats and reorders, and leaders that crash or freeze.
TLC also has to refute two broken versions of it. One result surprised us: behind the database fence, the epoch inside the
order is redundant. The version alone is already safe, because every version comes from the same fenced rows. And the epoch at
the home cannot replace the fence, since a home that has heard nothing from the new leader has nothing to compare with. We
keep both; the epoch still protects homes if a version counter is ever wrong.

    $ spec/check.sh
@@SPEC@@

The Kotlin saga is tied to that model twice (`SagaTest.kt`). TLC exports 300 random paths (`spec/check.sh traces`); the saga
takes the same steps and must have the same books after each. That covers the saga's transitions, not the SQL around it. In the
other direction a property test lets the saga decide for itself against a random network and checks the same invariants.

## Run and test only this module

Everything, with real Kafka and PostgreSQL in containers (needs Docker and Java 25 or newer):

    cd services/dispatch && ./gradlew check

`StoryTest` runs two instances as real processes, kills them without warning, freezes each past its lease, and lets homes stay
silent, refuse, break, lie, deliver too little and go offline. At the end every order in the database has reached Kafka, every
home at work has exactly one verdict, and the manifest matches. Its second test arms and settles 10,000 homes:

@@SCALE@@

In the platform: `./ballast up`, then `curl localhost:7430/v1/awards/award-1`.

## What it deliberately does not do

- **One award at a time.** A home holds one order, so the next award is planned when the previous one has ended. Homes are
  uncovered for as long as arming takes at each change of period.
- **It does not judge the frequency a home recorded.** A home that invents a calm frequency owes less, but it is also paid no
  more than its meter shows.
- **It does not correct a verdict.** That would be a new message of its own kind, and nothing asks for it yet.
- **It does not take homes in after the snapshot,** not even one that recovers. The next award does.
- **It does not spread the reading of inputs over instances.** One leader reads everything; the second instance is there to
  take over, not to share the work.
