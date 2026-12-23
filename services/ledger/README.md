# ledger

Pays every home exactly once for the power it kept ready and the energy it delivered, in double-entry books that balance to the
last millionth. It believes a list of deliveries only when the count, the sum and the hash of what arrived match the manifest.

## Why Java

The hard part here is saying precisely what can happen and then handling all of it, and modern Java does that without a framework:
a `Fact` is one of three records, an `Outcome` is waiting, parked or settled, and a `switch` that forgets a case does not compile.
Spring Boot supplies the plumbing around it (Kafka, transactions, HTTP, telemetry) and stays outside the rules: `ArchitectureTest`
fails if the `domain` package uses anything but the Java library. Virtual threads carry the blocking HTTP and outbox work, so no pool needs
tuning. SQL is written by hand with `JdbcClient`: fewer than thirty fixed statements do not repay jOOQ's code generator and its build-time
database.

## How it works

```mermaid
flowchart LR
  A[market.awards.v1] --> I[Inbox]
  D[delivery.verified.v1] --> I
  M[delivery.manifest.v1] --> I
  I -->|one transaction per batch| L[Ledger<br/>pure domain]
  L --> B[(facts, books, outbox)]
  B --> O[Outbox] --> P[ledger.postings.v1]
  B --> H[GET /v1/books<br/>GET /v1/accounts/id]
```

1. **Keep.** Every message becomes a fact. A later message about the same award, event, or home and event replaces the earlier
   one, also if it repeats what was said before that: the last word counts. So a wrong manifest is repaired by sending the right one again.
   "Later" means the order in which Kafka delivered messages with one key, the only order the contract promises.
2. **Reconcile.** An event settles when its award and its manifest are here and the newest delivery of each home matches the manifest in count,
   sum and SHA-256. Too few deliveries: it waits. Anything else that differs: it is parked with the reason and nobody is paid.
3. **Book.** The entries below are appended together with one outbox row per posting and the place in each topic. So nothing is read
   twice, and a ledger with an empty database starts at the beginning by itself, whatever Kafka remembers of it. If a topic ends before
   that place, Kafka was replaced, and it is read from its beginning.
4. **Publish.** The outbox sends each posting and deletes it after Kafka confirms. A crash in between sends it again with the same id.

A message that can never be used (not protobuf, unknown verdict, negative energy, an id that could forge a line of the hash) goes to the table
`rejected` with the reason and is counted. It does not block the ones behind it.

### The rules about money

All of them are in [`Tariff.java`](src/main/java/io/vanja/ballast/ledger/domain/Tariff.java). Amounts are millionths of a currency unit. The two prices come
from the award; **the fee, the penalty rate and the forfeit are assumptions of this project, not market rates.**

| Entry | Once per | From → to | Whole amount | Shared by |
|---|---|---|---|---|
| Availability | award | operator → homes | price × megawatts sold and armed × hours | equally |
| Penalty for `ABSENT` | award | home → operator | its availability share | – |
| Fee on availability | award | homes → platform | 10 % of what homes keep | availability share |
| Utilisation | event | operator → homes | price × accepted joules ÷ 3.6 × 10⁹ | accepted joules |
| Penalty for `SHORT` | event | home → operator | 150 % of the price of the missing joules | missing joules |
| Fee on utilisation | event | homes → platform | 10 % of what homes earn | utilisation share |

- **`DISPUTED`**: the home gets nothing. Its availability share and the value of the energy its *meter* saw, up to 5 % more than was owed, go to
  `held:<device>`, free of fee, until a corrected manifest decides. The meter counts because a device can inflate its own evidence. **Nothing releases held money yet:** the ledger would follow a corrected manifest, but dispatch never sends one.
- **What stood ready**: the operator pays for the watts it bought or the watts that homes had confirmed when an event began (`armed_w` in the manifest),
  whichever is less. With several events in a period, the least of them counts for all of it, in whatever order they arrive.
- **Who shares an award**: every home named in any settled event of it. If a home was good in one event and absent in another, the worse counts.
- **Rounding**: once per entry, on the whole, down. The parts are rounded down too and the millionths left over go to the largest remainders, ties to the
  smaller device id. So the parts always equal the whole. Products are computed with `BigInteger`; there is no floating point.

**Worked example.** Four homes, an award of 0.016 MW, all of it armed, for four hours at 12 per megawatt and hour and 180 per megawatt hour. In one event each home
owes 100,000 J. Home 1 delivers all of it, home 2 delivers 40,000 J, home 3 is absent, home 4 is disputed and its meter saw 70,000 J.
`TariffTest` checks every number:

| Entry | operator | home-1 | home-2 | home-3 | held:home-4 | platform |
|---|---:|---:|---:|---:|---:|---:|
| Availability: 0.016 × 4 × 12 = 0.768 | −768,000 | 192,000 | 192,000 | 192,000 | 192,000 | |
| Penalty, absent | 192,000 | | | −192,000 | | |
| Fee | | −19,200 | −19,200 | | | 38,400 |
| Utilisation: 210,000 J × 180 ÷ 3.6 × 10⁹ = 0.0105 | −10,500 | 5,000 | 2,000 | | 3,500 | |
| Penalty, short: 60,000 J × 180 × 1.5 ÷ 3.6 × 10⁹ = 0.0045 | 4,500 | | −4,500 | | | |
| Fee | | −500 | −200 | | | 700 |

### HTTP

- `GET /v1/books`: `postings`, `sum_micros` (always 0), `unbalanced_entries` (always 0), the events settled, waiting and parked with the
  reason, messages rejected, and postings not yet published.
- `GET /v1/accounts/{id}`: the balance per currency and the 200 newest entries. Ids are `operator`, `platform`, `member:<device>`, `held:<device>`.

## The hard part

Messages arrive twice, late, in any order, and may be corrected after the money has moved. Handling each case on its own is how ledgers go
wrong. [`Ledger.java`](src/main/java/io/vanja/ballast/ledger/domain/Ledger.java) has one case: it works out what the books *should* say from the facts it holds, compares that with
what they *do* say, and appends the difference. A duplicate makes no difference. A corrected manifest makes one reversal and one new entry.

That leaves the ids. A reader keeps the first posting with a given id, so an id must never come back with other content, not even from a ledger
that lost its database and read the topics again in another order. [`Entry.java`](src/main/java/io/vanja/ballast/ledger/domain/Entry.java) derives it from what the entry says and how often the books have
said it before: `<event>.utilisation.<hash of the content>.<n>`. The rebuilt ledger may take other detours, but each detour is an entry with its
reversal, so what readers hold still adds up to the same balances. `LedgerPropertyTest` checks this on 2,000 random stories.

That holds for the rebuild itself, not for every correction after it. If the first books went from X to Y and back to X, readers hold `X.0` with its reversal and
`X.1`. The rebuilt books know only `X.0`. Should X now be corrected to Z, they publish `X.0.reversal`, which readers already have and skip, and `Z.0`: readers
then hold X and Z. The ledger's own books stay right. Reading `ledger.postings.v1` before the first booking would close this.

Three more places where money could leak, and what closes them:

- **Two ledgers at once.** Each could receive half of an event and wait for the other for ever. Every batch takes one advisory lock in PostgreSQL first.
  PostgreSQL ends a transaction that sleeps for 15 seconds, so a ledger that freezes does not keep the lock.
- **The books themselves.** Triggers in [`V1__books.sql`](src/main/resources/db/migration/V1__books.sql) refuse update, delete and truncate, and refuse an entry whose sides do not arrive in one
  statement and add up to zero.
- **A batch that fails.** It is tried again for ever and logged each time. Spring Kafka's default gives up after ten attempts and moves on.

## Run and test only this module

From this directory, with Docker (the compiler and Gradle run in the container; the integration tests start Kafka and PostgreSQL beside it):

    docker run --rm -v "$PWD/../..":/ballast -w /ballast/services/ledger -v ballast-ledger-gradle:/home/gradle/.gradle \
      -v /var/run/docker.sock:/var/run/docker.sock -e GRADLE_USER_HOME=/home/gradle/.gradle \
      -e TESTCONTAINERS_HOST_OVERRIDE=host.docker.internal --add-host host.docker.internal:host-gateway \
      gradle:9.8.1-jdk25 gradle check

`gradle test` runs only the tests that need no Docker. `gradle spotlessApply` formats. The compiler runs with all warnings and Error Prone, and any warning fails
the build.

| Claim | Test |
|---|---|
| Any order, any duplicates, same journal | `LedgerPropertyTest.anyOrderAndDuplicationGivesTheSameJournal` |
| Corrections in any order, same balances | `LedgerPropertyTest.withSharedAwardsAndCorrections…` |
| Parts equal the whole | `SharesTest.partsAlwaysEqualTheWhole…` |
| Killed while booking, killed after sending: nothing lost, nothing doubled | `LedgerIntegrationTest.killed…` |
| Standing ready is paid for the least that was armed, in any order of arrival | `LedgerPropertyTest.standingReadyIsPaid…` |
| A frozen ledger does not stop its twin | `LedgerIntegrationTest.aLedgerThatFreezes…` |
| Two ledgers, kills, a start with an empty database, topics that became shorter | `LedgerIntegrationTest.anyOrderTwoLedgers…` |
| The right manifest sent again repairs a parked event | `LedgerPropertyTest.theRightManifest…` |
| The database refuses to change or unbalance the books | `LedgerIntegrationTest.theDatabaseItselfRefuses…` |

### Memory

The container is limited to 400 MiB. Measured on 2026-12-22 (arm64, Docker Desktop): 190 MiB after start; at most 329 MiB, page cache included,
after settling ten events of 10,000 homes each, which is 400,040 postings. Read it on a running stack with

    docker stats --no-stream ballast-ledger-1
    docker exec ballast-ledger-1 cat /sys/fs/cgroup/memory.peak

## What it deliberately does not do

- **Decide.** Who delivered what is dispatch's verdict, and prices are the market's. The ledger only refuses to pay on a list it cannot verify.
- **Pay for readiness without an event.** It learns from a settled event which homes stood behind an award, and how much was armed. In a period without one
  no money moves at all: the homes get nothing for standing ready, and the operator pays nothing. A real market would need dispatch to publish what
  was armed at the end of each period.
- **Withdraw a home.** A corrected manifest can change what a home delivered, not remove the home: the contract has no message for that, so the event would be parked.
- **Undo a payment because a correction is incomplete.** Until the corrected manifest and deliveries match, the earlier settlement stands and the event shows as parked.
- **Move money, convert currencies or make invoices.** Balances are kept per currency and never added across them.
- **Guard against the database's owner**, who can drop a trigger.
