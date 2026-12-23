# 0003 One clock for the island

**Status:** accepted, December 2026

## Context

A market period lasts four hours, a payment waits fifteen minutes for late evidence, and a visitor has two minutes. The same event must also
get the same name when it is replayed tomorrow. Neither works if services ask the computer for the time.

## Decision

The island has its own time, in whole microseconds. `edge` owns it and publishes an anchor: at this moment by the wall clock it was this moment
on the island, and time runs at this speed. Everybody computes the rest.

- **Rules of the business use island time:** when a gate closes, how long an order is valid, when an event opened, when evidence is late.
- **Machinery uses the wall clock:** leases, retries, timeouts, rate limits. A lease that runs ten times faster in a fast demo would be a bug.

Each service reads a clock in one place. [`checks/clocks.py`](../../checks/clocks.py) fails the build when a clock is read anywhere else,
the clock of a database included. The exceptions are listed there with their reasons.

## What else was possible

**Shorten every period for the demo.** Then the demo runs other rules than the ones that are explained.

**Give each message a timestamp and use nothing else.** It works for events. It does not work for silence: somebody has to notice that an
answer did *not* come.

## What it costs

- Every developer has to know which of the two times a rule means. It is the most common question in this code.
- Island time can jump. Each service had to say what happens to a period that a jump leaves behind. The market does not sell it.
- The time of `edge` never runs backwards, but a reader's can, once after every fast run. Until the new anchor arrives, a reader goes on at the
  old speed. After a run at speed 10 it is therefore ahead by nine times the delay, and then steps back: 0.9 s for a delay of 100 ms, three minutes if
  Kafka was away for 20 s. What it decided meanwhile stays decided, and that much too early: a gate closed, an award released, a grace over.
  A service must not assume that it sees a moment only once.
- Starting again at zero means starting with empty databases.
