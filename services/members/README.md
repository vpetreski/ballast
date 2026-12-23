# members

Shows one home what its battery did, what that is worth, and how every amount came about, on a page that a person can check with a
pocket calculator. The same statement is there as JSON, and both are copied from Kafka and can be rebuilt from it at any time.

## Why Ruby

The work here is language: numbers, rules and exceptions have to end up in sentences that a home owner understands. Ruby reads close to
that. `paid.standing.none?(&:follows_earning?)` is the rule and its explanation, records are one line of `Data.define`, and the decoder
is a `case … in` over the five messages. `Rational` is in the language, so a price per kilowatt-hour is a fraction and never a float.
What the language does not check, others do: RBS signatures with Steep in its strictest setting, which works on Ruby 4.0, and RuboCop.

**No Rails.** Rails is right for many pages, forms and people who log in. This service has one page, one JSON answer and no forms. What it
needs from the web is Rack, Puma and a template engine that escapes by default (Erubi, the one Rails uses). The hard half of the service is a Kafka
consumer that commits its offsets in PostgreSQL, and Rails has nothing for that. **rdkafka and not Karafka:** Karafka manages offsets and
partitions, which is exactly what is done differently here, and it is LGPL while rdkafka is MIT.

## How it works

```mermaid
flowchart LR
  P[ledger.postings.v1] --> D[Decoder]
  V[delivery.verified.v1] --> D
  M[delivery.manifest.v1] --> D
  G[grid.events.v1] --> D
  A[market.awards.v1] --> D
  D -->|record| T[(one transaction:<br/>rows and offsets)]
  D -->|reason| T
  T -->|one snapshot| S[Statement<br/>pure]
  S --> H[GET /statements/device]
  S --> J[GET /v1/statements/device]
```

| File | What it is |
|---|---|
| [`statement.rb`](lib/members/statement.rb), [`account.rb`](lib/members/account.rb), [`section.rb`](lib/members/section.rb) | From rows to a statement. Pure: the same rows give the same statement. |
| [`tariff.rb`](lib/members/tariff.rb), [`calculation.rb`](lib/members/calculation.rb) | The ledger's published rules as sums that can be written down and repeated. Pure. |
| [`money.rb`](lib/members/money.rb), [`decimal.rb`](lib/members/decimal.rb) | The only way an amount is added or written. Pure. |
| [`page.rb`](lib/members/page.rb), [`views/`](views) | The words. |
| [`decoder.rb`](lib/members/decoder.rb) | From bytes to a record, or to a reason why not. |
| [`projector.rb`](lib/members/projector.rb), [`projection.rb`](lib/members/projection.rb) | Kafka to PostgreSQL. |
| [`reader.rb`](lib/members/reader.rb), [`web.rb`](lib/members/web.rb) | PostgreSQL to HTTP. |

**The offsets are rows.** They are written in the transaction that writes what was read, so a crash at any moment loses nothing and doubles
nothing. Kafka's own group offsets are not used: each partition is assigned from where the table says. After any fault, the service does
what it does at a start: read the offsets and go on from there. The connection that writes holds a lock in PostgreSQL. A second process waits
for it, and takes over when the first one is gone.

**A message that can never be used** goes to the table `rejected` with its place and the reason, is counted in `GET /healthz`, and
does not hold up the ones behind it.

### HTTP

- `GET /statements/{device}`: the page. No script, no request to anyone else, a content security policy that forbids both.
- `GET /v1/statements/{device}`: `device_id`, `currency`, `total_micros`, `lines`, and `held` for money set aside. A line has the ids of the
  ledger, the amount, `cancelled` and its `calculation` in words. `complete` is false while something is still missing. 404 before the first payment.
- `GET /healthz`: 200 once everything that was in the topics at the start has been read, while the database and Kafka answer. Otherwise 503.

## The hard part: a statement that cannot be wrong

A statement can be wrong in three ways: it does not add up, it explains an amount falsely, or it looks finished when it is not.

1. **It adds up because nothing is rounded.** Amounts are whole millionths, and all six digits are shown. The payments are small (four
   hours of standing ready are worth about 0.19), so rounding to two digits would hide them and break the sums. `Money#digits` is the one
   function that writes an amount, and two currencies cannot be added: that raises.
2. **An explanation is shown only if it is true.** The ledger sends amounts, not reasons. [`Section#calculation`](lib/members/section.rb) works out
   what the rules say from the energy, the power that stood ready, the prices and the number of homes, and compares the result with the amount that was booked. If they
   differ by more than the one millionth that dividing among the homes can move, the page says that it cannot show the calculation. The amount stays: the ledger decides it.
   So a changed fee in the ledger makes this page silent about the reason, never wrong.
3. **It says when it is not finished.** Topics keep no order between two postings, so a fee can arrive after the payment it belongs to, and a
   cancellation before the entry it cancels. `Section#complete?` asks what must follow from what is already known. While it is missing,
   the page says that the total will still change.

The number of homes that shared a payment is in no message. It is counted from the postings of the entry, and only when they add up
to zero: an entry in double-entry books sums to zero only when all of it is here.

**Corrections.** The ledger cancels an entry with a second one and books again. The page shows both, with the sums that led to them, which is why older
versions of a delivery and of a manifest are kept. A posting that comes again with another amount under the same id is refused and counted: a booked amount is
corrected by a reversal or not at all.

`test_every_amount_can_be_checked_by_hand` pays 2,000 random islands with a second implementation of the ledger's rules, reads every printed calculation the way a
person would, numbers and signs only, and compares the result with the amount.

## Run and test only this module

Needs Docker, and Node for the browser. From anywhere:

    services/members/check                # all of it
    services/members/check static         # RuboCop, RBS and Steep
    services/members/check unit
    services/members/check integration    # the real process against a real Kafka and PostgreSQL
    services/members/check browser        # the real container in Chromium
    services/members/check load           # the numbers below, not a part of "all of it"

`BALLAST_PROJECT` and `BALLAST_PORTS` choose the stack, as for `./ballast`; the check adds `-check` to the name and removes what it started.

| Claim | Test |
|---|---|
| Every amount appears once, every column adds up, every calculation can be repeated | `StatementTest`, `PageTest`, on random islands |
| No bytes can stop the projection | `DecoderTest#test_no_bytes_do_anything_else` |
| `SIGKILL` each time something was written, duplicates, any order, garbage, then a rebuild from offset zero: the same JSON and the same page, byte for byte | `ProjectionTest#test_kills_…` |
| Two processes, one killed | `ProjectionTest#test_two_processes_…` |
| The database cuts every connection | `ProjectionTest#test_it_survives_losing_the_database` |
| Accessible (axe), no sideways scrolling at 390 and 1440 px, whole without scripts, prints on A4 | `browser/tests/statement.spec.ts` |

## Measured

On an Apple M4 Max, in Docker with 16 CPUs shared with other work, one run each.

| What | Result | How |
|---|---|---|
| Reading 10,000 homes and four events from offset zero: 140,019 messages | 12.8 s, about 10,900 a second | `check load`, from "projecting" to "caught up" |
| The page, 8 requests at a time, 4,000 in all | 12 ms in the middle, 22 ms at the 99th percentile | `check load` |
| The most memory the container ever used in that run | 119 MB; in earlier runs up to 174 MB, so the limit is 256 MB | `check load` |
| The image | 379 MB, runs as user 65532 on a read-only file system | `docker images`, `compose.yaml` |
| Every service together: this statement, the ledger's own account and the physics | 0.169149 on the page and in the ledger for `home-00001` | `./ballast up && ./ballast test`, then `GET :7480/v1/accounts/member:home-00001` |

With Kafka paused, `GET /healthz` answered 503 after one second while the page stayed readable, and 200 again after it went on. That was tried
by hand, no test covers it.

## Decisions

- **It also reads `market.awards.v1`.** The prices are nowhere else, and a payment without its price cannot be checked.
- **It also reads `delivery.manifest.v1`,** for one number: the power that the homes had confirmed when an event began. Standing ready is paid for that or for
  what was sold, whichever is less, and with several events the least counts. If it is less, the page says so.
- **The fee and the penalty rate are written here a second time.** No message carries them. They are used to explain and never to pay, and point 2 above
  catches the day on which they differ from the ledger's.
- **One process.** The web server and the projection share it, because one home reads its statement now and then. When the projection fails in a way it does not
  know, the process ends and is started again.
- **Traces and metrics, no log export.** A batch is a trace of its own with one link to every trace that led to it. Metrics in Ruby's OpenTelemetry are still before 1.0. Logs are the lines on standard output.

## What it deliberately does not do

- **Protect a statement.** It is a local showcase without member accounts: **anyone who can reach the port can read any home's statement.** A real one would need
  members who sign in, a proof of which home belongs to whom, that check on every request and not only on a link, a record of who read what,
  TLS, and limits on how fast somebody can try out names. None of it is hinted at here, because a login that protects nothing is worse than none.
- **Decide anything about money.** It never corrects the ledger, not even when a calculation does not fit.
- **Explain for ever.** Postings are kept without limit, deliveries, manifests and awards for 90 days. A database rebuilt after that has every amount and the total, but
  no calculation for the older ones, and the page says so.
- **Split a long statement into pages.** Everything a home ever earned is on one page.
- **Add up currencies.** The island has one. A home paid in two would get an error and not a sum.
