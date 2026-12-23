# Kafka is down, was restarted, or was replaced

**What you see.** The control room stands still. The health of `gateway` is 503 at once, that of `forecast` and `copilot` soon after. `dispatch`, `market`,
`ledger` and `pulse` stay at 200: they wait, and complain in `./ballast logs`.

**What it means.** Nothing passes from one service to another. What is already in a database stays there; what homes have to prove stays on their disks.

**Is anybody without power or money?** Not without power: the homes ask nobody. Money comes later, not less: if a unit fails while
Kafka is away, nobody sees it, but the homes keep their signed evidence, and the event is named and paid from it afterwards.

## Look

```sh
docker ps --all --filter name=ballast-kafka-1 --format '{{.Names}}: {{.Status}}'
for n in 10 20 30 40 50 60 70 80; do echo "74$n $(curl -s -m 3 -o /dev/null -w '%{http_code}' localhost:74$n/healthz)"; done
curl -s -m 5 localhost:7410/v1/state; echo
```

```
ballast-kafka-1: Exited (143) 40 seconds ago
7410 200
7420 503
7430 200
7440 200
7450 503
7460 503
7470 200
7480 200
{"armed":50,...,"gateway":{...,"streams":1,"unconfirmed":0},...}
```

## Act

**It is stopped.** Start it. If the container is gone, `./ballast up` makes a new one. Both find the old data, because it is in a volume:

```sh
docker start ballast-kafka-1 || ./ballast up
```

We removed the container during a period: the award and the manifest in Kafka were still there, and the next event was paid.

**The volume is gone too.** Everything Kafka held is gone with it. `./ballast up` makes an empty Kafka with empty topics. `gateway` notices by itself.
Its health is 503 with the reason, then the process ends, and Docker starts it again. Here that took eleven seconds from the moment we removed the volume:

```
{"service":"gateway","status":"kafka topic device.acks.v1: UNKNOWN_TOPIC_OR_PARTITION: This server does not host this topic-partition."}
{...,"level":"ERROR","msg":"gateway failed","service":"gateway","error":"kafka topic device.acks.v1 was replaced"}
{...,"level":"INFO","msg":"ready","service":"gateway",...}
```

`edge` does not notice. It told the time to the old Kafka, and says it again only when its clock changes or it starts. Until then a service that is
restarted does not know what time it is on the island. So:

```sh
./ballast up
docker restart ballast-edge-1
```

From now on the database of the ledger is the only copy of what was paid before. [Do not rebuild it](rebuild-the-ledger.md) from this Kafka.

## How you know it is over

Twenty seconds after the start every port above said 200 and `unconfirmed` was 0. The time of the newest picture moves:

```sh
curl -s localhost:7440/v1/grid; echo; sleep 3; curl -s localhost:7440/v1/grid
```

```
{...,"at_us":943700000,"frequency_uhz":50000000,"reporting":50,"homes_power_w":0}
{...,"at_us":947000000,"frequency_uhz":50000000,"reporting":50,"homes_power_w":0}
```

## Was there an event that nobody saw?

Evidence that belongs to no event yet shows it:

```sh
docker exec ballast-postgres-1 psql -U postgres dispatch -c "select from_us, to_us, count(*) as homes, sum(delivered_j) as joules from evidence where event_id is null group by 1, 2"
```

```
  from_us  |   to_us   | homes | joules
-----------+-----------+-------+---------
 504935000 | 631436000 |    50 | 5599187
```

Here a unit had failed while Kafka was away. This was six seconds after Kafka had started. After 27 seconds `pulse` had named the event from this evidence,
the homes were paid, and the query found nothing. If rows stay for minutes, [the event is not settled](event-not-settled.md).

## Write down

From when to when, whether the container was the same one, and each event that nobody saw: when it was named, and whether it was settled.
