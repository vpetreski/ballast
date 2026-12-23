# 0007 Books that are only added to

**Status:** accepted, December 2026

## Context

Results arrive twice, late, in any order, and are sometimes corrected after the money has moved. Each case can be handled with its own code, and
the cases that nobody thought of are the ones that pay twice.

## Decision

The ledger has one rule instead of many cases. It works out what the books should say from everything it knows, compares that with what they do say,
and appends the difference. Hearing something twice makes no difference. A correction makes a reversal and a new entry.

- Entries are never changed or deleted. Triggers in PostgreSQL refuse it, and refuse an entry whose two sides do not add up to zero.
- Amounts are whole millionths. Rounding happens once per entry, on the whole, and what is left over goes to homes by a fixed rule. The parts
  always equal the whole.
- An event is paid only when the deliveries that arrived match the manifest in number, sum and hash.
- The id of an entry follows from what it says and from how often the books have said it before. A ledger that lost its database and reads all topics
  again comes to the same balances, and what it publishes does not change what readers already hold.

## What else was possible

**Remember the ids of processed messages, and skip repetitions.** It handles repetition and nothing else. Corrections and disorder need more
code, and that code runs rarely.

**Keep only balances.** Then nobody can say why a balance is what it is.

**A database made for ledgers.** A good idea at another size. Here the rules about money are the interesting part, and PostgreSQL can hold them to account.

## What it costs

- Every batch is computed under one lock. The ledger is as fast as one writer.
- A detour stays visible for ever: a wrong payment, its reversal and the right one are three entries.
- A rebuilt ledger does not know the detours of its first life. If a payment had been changed and changed back before the loss, and is corrected once more
  after it, readers count the old payment beside the new one, because the reversal has an id they already know. Reading its own published postings first would close this.
- Whoever owns the database can drop a trigger. The books protect against mistakes, not against their owner.
