# 0008 Sell what is there nine times in ten

**Status:** accepted, December 2026

## Context

Ten thousand batteries of 5 kW are 50 MW on their labels. On a given evening some are empty, some are offline, and they fail together: a warm evening
drains many of them at once, and an internet outage takes a whole district. Somebody has to say how much to promise.

## Decision

Promise the P10 of the fleet: the power that is there nine times in ten. It is computed for the fleet as a whole, from days on which everything
happened together, and not by adding up the homes. Never more than 4 kW per home.

## What else was possible

**The nameplate.** In our invented year that promise was never kept.

**The P10 of each home, added up.** One home is there or it is not, so its P10 is all or nothing, and the sum is wrong in both directions.

**Treat homes as independent.** Their bad luck then cancels out on paper. In the evenings, which this exists for, that breaks four promises in ten.

**The quantile that earns most.** We computed it. With our prices, a promise that is broken costs less than it earns up to about P51, or always, depending on
how homes fail. So **money alone would let us sell much more,** and the reason not to is not in the ledger: the operator plans with the number, and each
megawatt that is missing is missing at the worst moment. A better tariff would make the honest promise the profitable one. This one does not, and we say so.

## What it costs

- Power that was there on most evenings is not sold.
- In the evenings of our invented year the promise was kept 83.5 % of the time and not 90 %. A model that remembers one year meets years that are worse.
- All of this is about an invented past. Real homes would need real data, and the method is the only part that carries over.

The numbers are in [`services/forecast`](../../services/forecast/README.md) and [`services/market`](../../services/market/README.md).
