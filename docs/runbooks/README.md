# Runbooks

One page for each situation that an operator of Ballast can meet. Start with what you see.

| What you see | Page |
|---|---|
| `dispatch` does not answer, or nobody is armed and nothing is settled any more | [Dispatch has no leader](dispatch-no-leader.md) |
| Power was sold, and the homes are not armed for it | [An award is not armed](award-not-armed.md) |
| A unit failed a while ago, and nobody was paid, or `parked_events` in the books is not empty | [An event is not settled](event-not-settled.md) |
| The control room stands still; several services complain about Kafka | [Kafka is down, was restarted, or was replaced](kafka.md) |
| A member says: my battery worked, and you paid nothing | [A home and its meter disagree](disputed-home.md) |
| The database of the ledger is lost or empty | [The ledger has to be rebuilt from Kafka](rebuild-the-ledger.md) |
| An event has no explanation, or a very short one | [The copilot has no explanation](no-explanation.md) |
| Somebody knows the operator's password who should not | [Change the operator's password](operator-password.md) |

An alert brings its own page: [evidence-kept](../../infra/observability/runbooks/evidence-kept.md),
[message-refused](../../infra/observability/runbooks/message-refused.md), [orders-answered](../../infra/observability/runbooks/orders-answered.md) and
[verdicts-paid](../../infra/observability/runbooks/verdicts-paid.md).

## Before you do anything

Three questions, in this order. All pages use the same words for the answers.

1. **Is anybody without power?** `customers_cut_w` in `curl -s localhost:7410/v1/state` is 0 when nobody is.
2. **Are the homes armed?** `armed` in the same answer. Armed homes need none of the other services when a unit fails, so you have time.
3. **Which service is it?** `./ballast status` lists the containers. A service that runs and cannot work says 503 at `/healthz`; `./ballast logs SERVICE` says why.

Restarting a service loses no data: each goes on where its last transaction ended. **Two commands do lose it:** `./ballast down` deletes every database and all of
Kafka, and removing the Kafka container deletes what is in Kafka. Do not leave `gateway` stopped: two deadlines run while the homes are cut off,
35 seconds while an [award is being armed](award-not-armed.md) and 15 minutes after an [event](event-not-settled.md).

## How these pages were made

Each situation was brought about on a running copy with 50 homes, by stopping and starting containers or through the documented endpoints, and every
command was run there. The output is real and shortened; `...` marks what was left out. That copy had a name and ports of its own. They are
written here as the ones you get from `./ballast up`: containers `ballast-<service>-1`, ports 74xx. If you set `BALLAST_PROJECT` or
`BALLAST_PORTS`, change them accordingly.

Island time is the clock of the simulation, in microseconds. It runs as fast as yours, except during a run that was started faster.
