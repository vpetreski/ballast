# 0002 The homes act by themselves

**Status:** accepted, December 2026

## Context

When the largest unit of the island trips, 60 of 400 MW are missing at once. Without help the frequency crosses the first cut-off line
in little more than a second. Home batteries can react in a fraction of that, if somebody tells them to in time.

## Decision

Nobody tells them. Long before anything happens, each home receives a signed order that says how much to give at which frequency, and
until when. It keeps the order on its own disk. When frequency falls, it reads its own meter and follows the curve. The cloud decides who
is armed, watches, checks and pays. It is not needed while the frequency is falling.

The rule behind it: **the clock picks the architecture.** Milliseconds belong to the device, seconds to the services that watch, minutes and
hours to those that plan and pay.

## What else was possible

**Command the homes from the cloud when frequency falls.** It is simpler: one place decides, and a change takes effect at once. The same
batteries, commanded with a round trip of 1.5 s, change nothing: a fifth of the island is cut off, as if there were no batteries.

| Run | Lowest frequency | Customers cut off |
|---|---:|---:|
| A: conventional reserve only | 48.535 Hz | 20 % |
| B: and homes that act by themselves | 49.195 Hz | none |
| C: and the same homes, commanded through the cloud | 48.535 Hz | 20 % |

These are results of a simulation ([`reports/sweep.json`](../../reports/sweep.json)), and they have a limit that belongs here: **a cloud that
answers within 0.6 s also cuts nobody off,** and so does the slow one when the grid has an inertia of 5.5 s or more instead of 3. The cloud is
not always too slow. It is one more thing that has to work at the worst moment, and the homes do not need it to.

The idea is not ours. German grid operators demand it, and Australian homes have done it: see [sources](../sources.md).

## What it costs

- A home acts on an order that may be hours old. So orders expire, and a newer one always wins ([0005](0005-fenced-orders.md)).
- A wrong curve is wrong in ten thousand places. So there are limits which even an approved change cannot leave.
- What a home did is known only afterwards. So it signs what it recorded, and an independent meter is compared with it ([0004](0004-two-paths.md)).
