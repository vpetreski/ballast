# 0005 Orders that survive a leader

**Status:** accepted, December 2026

## Context

One instance of `dispatch` arms ten thousand homes, and another waits to replace it. An instance can freeze for a minute, wake up, and go on
as if it were still in charge. The network loses, repeats and reorders. If two leaders each find replacements for the same silent home, more
power is promised to the island than was sold.

## Decision

Three things, each for a different failure:

1. **A fence in the database.** The leader holds a lease with a number, the epoch. Every transaction first renews the lease for that epoch. A
   leader that was replaced cannot write anything any more.
2. **An outbox.** An order is stored in the same transaction as the decision behind it, and sent afterwards. So a successor knows
   every order that may be out there.
3. **Homes obey the newest order only.** They store the highest `(epoch, version)` they ever accepted, and refuse everything older.

An order whose fate is unknown counts as accepted. Everything that may be out there may never add up to more than a ceiling, the award plus 5 %.

The protocol is written in TLA+ ([`spec/Dispatch.tla`](../../spec/Dispatch.tla)). The model checker tries every order of events for three homes, two
instances and one change of leader. It must also find the fault in three versions that were broken on purpose.

## What else was possible

**A consensus system for the lease,** such as etcd. The lease and the data it protects would then live in two places, and a check in one says
nothing at the moment of writing to the other. In one database, the check and the write are the same transaction.

**No epoch, only a version.** The model checker surprised us here: behind the fence, the version alone is already safe. We keep the epoch, because it
still protects the homes if a version counter is ever wrong.

**A central order that all homes read.** Simple, but a home that is offline during the change would follow the old one.

## What it costs

- PostgreSQL is the referee. Without it nobody leads, and armed homes go on with the orders they hold.
- Restoring that database from an old backup repeats epochs, and homes refuse orders until the number has caught up.
- One leader does all the work. A second instance makes the service safer, not faster.
