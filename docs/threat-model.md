# Threat model

What Ballast protects, where it checks, which test shows it, and what is missing. It describes a simulation on one computer. Before real homes, every one of
[the gaps](#4-known-gaps) has to be closed.

## 1. What is worth protecting, in this order

1. **Homes stay safe and keep their reserve.** No order reaches the household's part of the battery. ([0002](adr/0002-homes-decide.md))
2. **Orders come only from the dispatcher.** Batteries that obey a stranger endanger the grid they should support. ([0005](adr/0005-fenced-orders.md))
3. **Payments follow real deliveries.** A home's claim is compared with its meter, and paid once. ([0004](adr/0004-two-paths.md), [0007](adr/0007-append-only-books.md))
4. **A person decides about changes.** A model may propose and never approve. ([0009](adr/0009-proved-sentences.md))
5. **The record cannot be rewritten.** A mistake in the books is corrected by a new entry. ([0007](adr/0007-append-only-books.md))

## 2. The boundaries

```mermaid
flowchart LR
  subgraph homes["1 · homes, one process"]
    H["edge<br/>device and meter keys"]
  end
  subgraph door["2 · gateway"]
    G["gateway<br/>public keys only"]
  end
  subgraph inside["3 · internal network"]
    K[("Kafka<br/>no authentication")]
    D["dispatch<br/>signing key"]
    S["pulse, market,<br/>ledger, members"]
    F["forecast"]
    C["copilot<br/>operator password"]
    N["nginx"]
    P[("PostgreSQL<br/>a password per service")]
  end
  subgraph person["4 · browser"]
    B["the page<br/>operator's cookie"]
  end
  subgraph model["5 · writer process, only with an API key"]
    W["copilot-claude<br/>API key"]
  end
  H <== "mutual TLS" ==> G
  G <--> K
  K <--> D & S & C & F
  D & S & C --- P
  B -- "HTTP, 127.0.0.1" --> N
  N --> D & S & C
  N -- "state, start a trip" --> H
  W -- "questions" --> C
  C -- "event id" --> W
  W -- "HTTPS" --> A["Anthropic API"]
```

## 3. What is checked, and where

The number after a check is the decision it follows from. A check without one follows from none of the ten.

| Boundary | Trusted | Checked there | Test |
|---|---|---|---|
| **1** order → home | the key of `dispatch` | signature first; then name, newest `(epoch, version)`, expiry, power within the rating: [`home.rs`](../services/edge/crates/edge/src/home.rs) ([0002](adr/0002-homes-decide.md), [0005](adr/0005-fenced-orders.md)) | [`a_forged_order…`, `the_newest_order…`](../services/edge/crates/edge/src/home.rs) |
| **1** battery → grid | the simulated inverter | the household's part is kept apart: [`fleet.rs`](../services/edge/crates/island-core/src/fleet.rs) ([0002](adr/0002-homes-decide.md)) | [`the_household_keeps…`](../services/edge/crates/island-core/tests/properties.rs) |
| **2** connection | any certificate of our CA | TLS 1.3, client certificate: [`main.go`](../services/gateway/main.go) | [`TestStackTheDoor…`](../services/gateway/integration_test.go); a certificate of another CA: no test |
| **2** frames | unsigned state, acknowledgements, live readings | evidence and meters: that home's signature; the rest: a home named in `Hello`: [`session.go`](../services/gateway/session.go) ([0004](adr/0004-two-paths.md)) | [`TestWhatIsNotProven…`](../services/gateway/session_test.go) |
| **3** choice of homes | the state a home reports | 15 minutes of full power above the reserve: [`Arming.kt`](../services/dispatch/src/main/kotlin/Arming.kt) ([0002](adr/0002-homes-decide.md)) | no test here; the same rule has one in [`forecast`](../services/forecast/tests/test_fleet.py) |
| **3** writes of a leader | PostgreSQL | the lease, for its own epoch: [`Database.kt`](../services/dispatch/src/main/kotlin/Database.kt); at most the award plus 5 % out there: [`Saga.kt`](../services/dispatch/src/main/kotlin/Saga.kt) ([0005](adr/0005-fenced-orders.md)) | [`FenceTest`](../services/dispatch/src/test/kotlin/FenceTest.kt), [`SagaTest`](../services/dispatch/src/test/kotlin/SagaTest.kt) |
| **3** evidence → verdict | the frequency a home recorded | both signatures again, a known order: [`Settlement.kt`](../services/dispatch/src/main/kotlin/Settlement.kt); evidence and meter agree: [`Verdict.kt`](../services/dispatch/src/main/kotlin/Verdict.kt) ([0004](adr/0004-two-paths.md)) | [`KeysTest`](../services/dispatch/src/test/kotlin/KeysTest.kt), [`SettlementTest`](../services/dispatch/src/test/kotlin/SettlementTest.kt), [`CurveAndVerdictTest`](../services/dispatch/src/test/kotlin/CurveAndVerdictTest.kt) |
| **3** evidence → event | a tenth of the homes, at least five, when nobody heard the grid live | each home's signature; that they began to write in the same moment; that pulse has no live readings from then: [`evidence.ex`](../services/pulse/lib/pulse/evidence.ex) ([0004](adr/0004-two-paths.md)) | [`evidence_test.exs`](../services/pulse/test/pulse/evidence_test.exs), [on a real Kafka](../services/pulse/test/integration/evidence_test.exs) |
| **3** verdicts → payment | whoever wrote verdicts and manifest | count, sum and hash: [`Manifest.java`](../services/ledger/src/main/java/io/vanja/ballast/ledger/domain/Manifest.java) ([0007](adr/0007-append-only-books.md)) | [`aManifestThatDoesNot…`](../services/ledger/src/test/java/io/vanja/ballast/ledger/domain/LedgerPropertyTest.java) |
| **3** books | the owner of the database | triggers refuse changes and unbalanced entries: [`V1__books.sql`](../services/ledger/src/main/resources/db/migration/V1__books.sql) ([0007](adr/0007-append-only-books.md)) | [`theDatabaseItself…`](../services/ledger/src/integrationTest/java/io/vanja/ballast/ledger/LedgerIntegrationTest.java) |
| **3** databases | the administrator's password | an owner and a password per service: [`10-databases.sh`](../infra/postgres/10-databases.sh) ([0006](adr/0006-kafka-and-outbox.md)) | no test |
| **3** decision → `dispatch` | whoever wrote the decision | deadband 10 to 50 mHz, full power at 200 to 800 mHz: [`Curve.kt`](../services/dispatch/src/main/kotlin/Curve.kt) ([0002](adr/0002-homes-decide.md), [0009](adr/0009-proved-sentences.md)) | [`StoryTest`](../services/dispatch/src/test/kotlin/StoryTest.kt) |
| **4** page → services | every reader | three `POST` paths, none from another site; content policy: [`nginx.conf`](../services/control-room/nginx.conf) | [headers](../services/control-room/tests/unit/repository.test.ts); [`a page of another site…`](../services/control-room/tests/door.test.ts); that any other `POST` is refused: no test |
| **4** decision | whoever knows the operator password | cookie, origin, JSON: [`api.py`](../services/copilot/src/copilot/api.py); the first one is final: [`decisions.py`](../services/copilot/src/copilot/decisions.py) ([0009](adr/0009-proved-sentences.md)) | [`test_doors.py`](../services/copilot/tests/test_doors.py), [`test_only_an_operator…`](../services/copilot/tests/test_stack.py) |
| **5** draft → proposal | nothing | size, citations, every sentence, the limits of a change: [`check.py`](../services/copilot/src/copilot/check.py) ([0009](adr/0009-proved-sentences.md)) | [`test_a_model_that_obeys…`](../services/copilot/tests/test_claude.py), [`test_check.py`](../services/copilot/tests/test_check.py) |
| **5** network of the writer | Docker | no password, no Kafka in it: [`compose.yaml`](../services/copilot/compose.yaml) ([0009](adr/0009-proved-sentences.md)) | no test |

Every port is published on 127.0.0.1 only ([0010](adr/0010-one-computer.md)): [`ports.py`](../checks/ports.py) reads every Compose file.

## 4. Known gaps

| Gap | What follows | What a real deployment needs |
|---|---|---|
| **One certificate for all concentrators** ([`provision.py`](../infra/identity/provision.py)) | Its holder can claim any home and send its unsigned frames. A false acknowledgement can make `dispatch` move a share that is still held: then the 5 % ceiling fails. | One each, `Hello` checked against its homes, signed acknowledgements and states |
| **One signing key for the fleet** | Its holder commands every home. A home checks neither how steep a curve is nor how long an order lasts. | Limits in a certified inverter; keys in hardware, one per district, with practised rotation |
| **One seed for all devices and meters** ([`identity.rs`](../services/edge/crates/edge/src/identity.rs)) | Its holder can sign evidence *and* the meter reading that should contradict it. | A key made inside each device and each meter |
| **Keys on disk** | They lie unencrypted in Docker volumes, passwords in `.env`. Certificates last a year; nothing renews or revokes them. | A secret store, short-lived certificates, revocation |
| **No authentication inside** ([`compose.yaml`](../compose.yaml)) | Kafka asks nobody who they are, also on its local port. Whoever reaches it can write awards, verdicts with a matching manifest, or a decision. | TLS, an identity and topic permissions per service, signed decisions and manifests |
| **No sign-in for reading** | Whoever reaches the ports reads any home's [statement](../services/members/README.md#what-it-deliberately-does-not-do), account and deliveries, and can start a trip or set faults in `edge`. | Accounts for members, a check on every request, a record of who read what |
| **One operator** ([`signin.py`](../services/copilot/src/copilot/signin.py)) | The record cannot say which person decided. The cookie lasts twelve hours without sign-out. Guesses are not limited; the password has 24 random bytes. | Personal accounts, a second factor, TLS |
| **Services own their tables** | The ledger's password is enough to drop the trigger that protects the books. | A separate role for migrations, a copy out of the service's reach |
| **The copilot is one process, the writer's network no wall** | Whoever takes over the copilot can publish a decision. On Docker Desktop the writer can reach local ports of the host, so also Kafka ([README](../services/copilot/README.md#who-can-do-what)). | Decisions in a service of their own; a way out to the API and nothing else |

## 5. Out of scope

- **The owner of the computer,** who has every key, and **real devices:** there are none here.
- **Floods.** Memory limits and bounded queues protect against load, not against an attacker.
- **The supply chain.** Most container images, for instance, are named by tag and not by digest.
- **The cloud drafts,** never applied ([0010](adr/0010-one-computer.md)), and **what Anthropic does** with the simulated data it is sent.
