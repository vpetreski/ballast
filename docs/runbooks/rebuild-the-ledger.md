# The ledger has to be rebuilt from Kafka

**What you see.** The database `ledger` is lost, damaged, or changed by hand.

**What it means.** The books follow from the awards, verdicts and manifests, and Kafka keeps those for 90 days. The ledger notes how far it has read in
its own database. So an empty database is all it takes: it reads everything again, from the beginning.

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
{"postings":508,"sum_micros":0,"unbalanced_entries":0,"settled_events":2,...}
FIRST
delivery.manifest.v1:0:0
market.awards.v1:0:0
...
NEXT
delivery.manifest.v1:0:2
market.awards.v1:3:1
...
```

Two events are settled, two manifests are there, and none of the topics has lost its beginning.

If not, stop here: something is older than Kafka's memory, or [Kafka was replaced](kafka.md). After we had removed its volume,
the books knew three settled events, and Kafka one manifest and no award. A rebuild would forget those payments. Restore a copy of the
database instead.

## Act

Keep the old database under another name; a rebuild that disappoints is then one rename away from undone.

```sh
docker stop ballast-ledger-1
docker exec ballast-postgres-1 psql -U postgres -c "alter database ledger rename to ledger_before"
docker exec ballast-postgres-1 psql -U postgres -c "create database ledger owner ledger" -c "revoke all on database ledger from public"
docker start ballast-ledger-1
```

```
ballast-ledger-1
ALTER DATABASE
CREATE DATABASE
REVOKE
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
{"postings":304,"sum_micros":0,"unbalanced_entries":0,"settled_events":2,"waiting_events":0,"parked_events":[],"rejected_messages":0,"unpublished_postings":0}
ledger_before|508|73f6e189ce4967fa8ec8e7f256e2e267
ledger|304|73f6e189ce4967fa8ec8e7f256e2e267
```

Fewer postings are not a loss. In the second event a home and its meter disagreed, so the first ledger had taken back what it booked after the first
one; the rebuilt one read both at once. It took three seconds.

**One limit.** The rebuilt ledger does not know the detours of the first. If a payment had been changed and changed back before the loss, and is corrected
once more after it, a member's statement counts the old payment beside the new one. The ledger's own books stay right
([0007](../adr/0007-append-only-books.md)).

To go back, stop the ledger again, drop the new database, rename the old one, and start: it goes on where it stopped. We did that after one more event,
and it booked the event it had missed.

## Write down

Why a rebuild was needed, both lines of the last command, and when `ledger_before` may be dropped. Not today.
