# 0006 Kafka between services, a database for each

**Status:** accepted, December 2026

## Context

Ten services in nine languages have to agree on what happened, although any of them can be stopped at any moment. Some of them, such as the
ledger, must be able to start again with an empty database and reach the same result.

## Decision

- Services tell each other facts through Kafka, as Protobuf messages from [`contracts/`](../../contracts). One list,
  [`contracts/topics.toml`](../../contracts/topics.toml), says who writes and who reads each topic. A check compares it with the code.
- Every service has its own database and its own password for it. Nobody reads another service's tables.
- A service that stores something and tells others about it writes both in one transaction, the message into an outbox. A relay sends it afterwards,
  and may send it twice.
- Therefore every reader must be able to hear everything twice. Where it matters, a message's id follows from what it says and not from chance.
- The ledger and the statements keep their place in each topic in their own database, in the transaction that writes what was read. An empty database is
  then all it takes to start again.

HTTP is for questions: a page or a person asks one service, and gets that service's answer.

## What else was possible

**Calls between services.** Simpler to follow, but then the ledger must be up when dispatch has a result, and a rebuilt ledger has nobody to ask
what happened last week.

**One database for all.** For a team of five this would be the better answer: one transaction instead of ten outboxes. With services in nine languages the
shared tables would become the real interface, without a contract.

**Kafka transactions instead of an outbox.** They cover Kafka and nothing else. `forecast` uses them, because it has no database.

**Avro with a schema registry.** One more service to run. Protobuf's compatibility rules can be checked in the repository.

## What it costs

- The state of the system is in many places, and "what happened to this event" needs a trace to answer.
- Each service carries the code for an outbox and for hearing things twice.
- Starting again reaches as far back as Kafka does: the ledger's inputs are kept for 90 days. Older results need a backup of its database.
- Kafka here has one broker and asks nobody for a password. That is fine on one computer and nowhere else.
