# Dispatch has no leader

**What you see.** `localhost:7430` does not answer, or its health is 503. A new award stays unarmed, an event stays unsettled.

**What it means.** One instance of `dispatch` leads, for as long as it renews a row in PostgreSQL every five seconds. Now nobody renews it: the
container is stopped or frozen, it cannot reach PostgreSQL, or it was started while Kafka was away. A leader that is already there survives an absence of Kafka.

**Is anybody without power or money?** Not without power: homes keep the order they hold until it expires, and answer a falling frequency by
themselves. Money for an event in the meantime comes later, not less: the evidence waits in Kafka.

## Look

```sh
docker ps --all --filter name=ballast-dispatch-1 --format '{{.Names}}: {{.Status}}'
docker exec ballast-postgres-1 psql -U postgres dispatch -c "select epoch, expires_at > now() as somebody_leads from lease"
curl -s -m 5 localhost:7410/v1/state; echo
```

```
ballast-dispatch-1: Exited (143) 8 seconds ago
 epoch | somebody_leads
-------+----------------
     1 | f
{"armed":50,...,"customers_cut_w":0,...,"homes":50,...}
```

## Act

| The first command says | Do |
|---|---|
| `Exited` | `docker start ballast-dispatch-1` |
| `(Paused)` | `docker unpause ballast-dispatch-1`. `./ballast up` cannot start a paused container and stops there. |
| `Up`, but the second fails or nobody leads | `./ballast logs --tail 3 dispatch \| cut -c1-260` says `term ended` once a second, and why. `PSQLException`: `docker start ballast-postgres-1`. `KafkaException`: [Kafka is down](kafka.md). |

Do not write to the table `lease`. It is what keeps two leaders apart, and it runs out by itself.

## How you know it is over

Within ten seconds or so:

```sh
docker exec ballast-postgres-1 psql -U postgres dispatch -c "select epoch, expires_at > now() as somebody_leads from lease"
./ballast logs --since 1m dispatch
```

```
 epoch | somebody_leads
-------+----------------
     2 | t
dispatch-1  | {"ts":"2026-12-23T00:22:30.307504298Z","level":"info","service":"dispatch","msg":"leading","epoch":2}
```

A new leader has a higher epoch. One that was only frozen goes on with its old one, because nobody took its place. What waited is done at once.
In another run a unit failed while dispatch was away, and the event was settled half a second after the new leader had begun.

## Write down

When it stopped and why, the epoch before and after, and each event that closed in between: look whether all of them are
[settled](event-not-settled.md).
