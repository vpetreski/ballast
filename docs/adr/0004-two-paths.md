# 0004 Two paths for telemetry

**Status:** accepted, December 2026

## Context

Each home reports once a second. The operator wants to see the newest value now. The accountant wants every value that money depends on, and
can wait a day. No single stream can promise both: what never loses anything must be able to wait, and what never waits must be able to lose.

## Decision

Two paths, over the same connection:

| | Live | Evidence |
|---|---|---|
| Used for | screens, and noticing that something happens | payment |
| When there is no room | dropped, the newest wins | waits in the home |
| Signed by the home | no | yes |
| Deleted at the source | at once | when Kafka has confirmed it |

Money never follows the live path. A second, independent signal comes from each home's meter, with its own key. `dispatch` pays only what
evidence and meter agree on, and a home whose evidence its meter contradicts is named.

`pulse` names an event from live readings. If the live path was gone when it happened, `pulse` names it later from the evidence of many homes, because an event without
a name would never be paid. What was seen live always wins.

## What else was possible

**One stream that loses nothing.** Then the screen falls behind exactly when it matters, because the backlog has to be read first.

**Pay from what the services saw live.** It needs no storage in the home. But an outage of the network during an event would cost the homes their
pay, and an outage is likely in just that minute.

## What it costs

- A home needs a disk and must survive a power cut in the middle of writing.
- The screen and the bill can differ. That is correct and still needs explaining.
- Two promises on one connection are hard to keep apart. The README of [`gateway`](../../services/gateway/README.md) is mostly about that.
- A home that lies the same way in its evidence and on its meter is paid. Only a seal on the meter helps against that.
