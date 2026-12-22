# Postmortem: no home would take its order

The first time the real gateway met the real dispatcher, none of the fifty homes got an order. Every service had passed its own tests. Nobody was at fault; the
contract was.

| | |
|---|---|
| **When** | 22 December 2026, from 14:36, when the second of the two was merged, to 14:40, when the contract was corrected |
| **What was seen** | "0 of 50 homes armed" in the end-to-end test |
| **Harm** | None. It happened on a laptop, before anything was published |
| **Found by** | The end-to-end test, on its first run with both real services |

## What happened

1. The gateway writes to Kafka with a client whose default is to compress with *snappy*.
2. The dispatcher reads with a client that unpacks snappy with native code. It writes that code to `/tmp` and loads it from there.
3. Our containers have a read-only file system, and their `/tmp` does not allow programs to run. Loading failed.
4. The error ended the leader's term. The next leader read the same message and failed the same way, again and again.

Each step is reasonable. A client may compress. A library may unpack itself. A container should not run programs from `/tmp`. A leader that cannot read should step down.

## Why no test had seen it

- The contract named topics, keys and messages. It did not say how the bytes are packed.
- The stand-ins that each service was tested against never compressed anything.
- So both sides were right by every rule we had written down, and by every test that followed from the rules.

## What was changed

The broker now stores every topic as gzip, whatever a client sends, because [`topics.toml`](../contracts/topics.toml) says so. Every reader we use can unpack gzip without
native code. The test stacks of the services set the same option.

We did not make `/tmp` executable. That would have repaired the symptom and given away a protection.

## What we learned

**A contract is about bytes and not only about fields.** And a stand-in is as polite as the person who wrote it: it shows that you understood each other, and never
what you both forgot.

## Four more, shorter

The same lesson in other clothes: each of these was green everywhere it was tested.

| What went wrong | Why the tests were green | What found it |
|---|---|---|
| The market closed its gate at the very moment at which the forecast for the next period was published. Every period after the first would have gone unsold | The test followed the story we tell, and that story ends in the first period | Reading the two rules side by side |
| The lights of the island were invisible in a normal browser on a wide-gamut screen. They were drawn with an opacity of zero, which only some machines forgive | The machines that run browser tests forgive it | Opening the page like a visitor |
| The page stopped looking for blackouts after seven seconds. A heavy grid can lose customers later than that, so it could have said that every light stayed on | The examples were the usual island | A test with random islands |
| The copilot proposed a steeper curve after an event in which it would have done harm | The telemetry in the tests was invented and too clean | Recordings of the real system |

Each now has a test that fails on the old code. The rule that came out of it: a part is finished when the real thing next to it has used it.
