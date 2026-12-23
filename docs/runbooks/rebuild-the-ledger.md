# The ledger has to be rebuilt from Kafka

**What you see.** The database `ledger` is lost, damaged, or changed by hand. Or it is new and empty: the health is 200, and
`localhost:7480/v1/books` says `"postings":0` although events were settled.

**What it means.** The books follow from the awards, verdicts and manifests, and Kafka keeps those for 90 days. A ledger with an empty database does
**not** read them again by itself: Kafka remembers that the group `ledger` has read them already. That memory has to go too.

**Is anybody without power or money?** Nobody is without power. Statements stay as they are while the ledger is away, and nobody is paid twice: a rebuilt
ledger gives every posting the id it had before.

## Look

Kafka must still hold everything the ledger was built from. Every number under `FIRST` must be 0, and the number of manifests at least the number of settled events:

```sh
curl -s localhost:7480/v1/books; echo
kafka() { docker run --rm --network ballast_default apache/kafka:4.4.0 "/opt/kafka/bin/$1" --bootstrap-server kafka:9092 "${@:2}"; }
echo FIRST; kafka kafka-get-offsets.sh --topic 'market.awards.v1|delivery.manifest.v1' --time earliest | sort
echo NEXT; kafka kafka-get-offsets.sh --topic 'market.awards.v1|delivery.manifest.v1' --time latest | sort
```

```
{"postings":1020,"sum_micros":0,"unbalanced_entries":0,"settled_events":9,...}
FIRST
delivery.manifest.v1:0:0
market.awards.v1:0:0
...
NEXT
delivery.manifest.v1:0:9
market.awards.v1:3:1
...
```

Nine events are settled, nine manifests are there, and none of the topics has lost its beginning.

If not, stop here: something is older than Kafka's memory, or [Kafka was replaced](kafka.md). After such a replacement the
same commands showed five settled events, one manifest and no award. A rebuild would forget those payments. Restore a copy of the
database instead.

## Act

Keep the old database under another name; a rebuild that disappoints is then one rename away from undone.

```sh
docker stop ballast-ledger-1
docker exec ballast-postgres-1 psql -U postgres -c "alter database ledger rename to ledger_before"
docker exec ballast-postgres-1 psql -U postgres -c "create database ledger owner ledger" -c "revoke all on database ledger from public"
docker run --rm --network ballast_default apache/kafka:4.4.0 /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server kafka:9092 --delete --group ledger
docker start ballast-ledger-1
```

```
ballast-ledger-1
ALTER DATABASE
CREATE DATABASE
REVOKE
Deletion of requested consumer groups ('ledger') was successful.
ballast-ledger-1
```

If the database is already gone, leave out the `rename`; then there is nothing to compare with below.

## How you know it is over

The books balance, nothing is waiting or unpublished, and every account has the same balance in both databases. The last column is a hash over
all balances:

```sh
curl -s localhost:7480/v1/books; echo
for db in ledger_before ledger; do docker exec ballast-postgres-1 psql -U postgres $db -Atc "select '$db', sum(n), md5(string_agg(account_id || ' ' || micros, ',' order by account_id)) from (select account_id, count(*) as n, sum(amount_micros) as micros from postings group by 1) as balances"; done
```

```
{"postings":918,"sum_micros":0,"unbalanced_entries":0,"settled_events":9,"waiting_events":0,"parked_events":[],"rejected_messages":0,"unpublished_postings":0}
ledger_before|1020|ac8db66042f08776dbc22106387404bf
ledger|918|ac8db66042f08776dbc22106387404bf
```

Fewer postings are not a loss. The first ledger had charged a fee and reversed it when a later event was settled; the rebuilt one read both at once.

To go back, stop the ledger again, drop the new database, rename the old one, delete the group once more, and start: it reads everything again and
books only what it does not know. We did, and it had its 1020 postings and the same balances.

## Write down

Why a rebuild was needed, both lines of the last command, and when `ledger_before` may be dropped. Not today.
