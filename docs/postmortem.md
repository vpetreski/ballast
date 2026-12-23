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

## What only doing it found

By then every service was real and every test was green. We found the rest by using the thing as somebody else would.

**We played the runbooks.** Each page was followed on a running system that we had broken on purpose. That showed five faults in services whose tests were green:

| The trouble | What happened | Now |
|---|---|---|
| Nobody saw the event live | Every home had acted and handed in its evidence. Without an event nobody was paid, for ever | The event is named from the signed evidence, and everybody is paid once |
| The homes do not get their orders | Whoever had not answered after 35 seconds counted as failed. If the connection was away for longer, the award stayed unarmed for its whole period | Silence is no answer. Silent homes are asked again |
| The ledger loses its database | Kafka still said that everything had been read, so an empty database stayed empty | The position is stored with the books, and is lost with them |
| Kafka is replaced by an empty one | The gateway held on to topics that no longer existed, and said it was healthy | It says why, ends itself and starts again |
| The watcher of the grid loses its database | It went on with the newest reading, and the fall it had not finished naming was gone | It reads again what Kafka still has, and names the same event |

**We started it on a clean machine.** The first start failed four times out of five. Two services built an image with the same name at the same moment, and one of them lost. On our own machine
the image was always there already.

**We let others read it.** Independent reviewers read the code and ran nothing. Among what they found, and no test had asked: one hostile home could stop the payment for everybody with a
single impossible number. The operator paid for power that no home had ever been armed for. And after a crash, the service that watches the grid could write down its history from a sixth of
the homes. Each has a test now.

**We planted faults in the checks.** Two of the rules for the cloud had never been able to refuse anything. A rule that has never said no has not been tested.

**We ran it on a small machine.** Two of our checks asked for four processors. The machines of GitHub have two, and refused.

**We believed a test that failed now and then.** One test of `pulse` failed on GitHub, and on our side in 16 of 90 runs when we gave it little processor time. It would have been easy to run it again. It
was right: Kafka still counted a `pulse` that had been killed while it joined, and had given it half of the partitions. The next one waited five seconds for them and then wrote down 88 seconds of
history with half of the homes. Now every `pulse` joins under the same name, so the successor takes the place of the dead one.

**We opened the demo on a phone, one day too late.** On an iPhone with Safari 26.2 the page was empty. One line used `using`, and what it needs, `Symbol.dispose`, does not exist there. The
browsers of our tests had it: they are newer than the phones people hold, and the one that calls itself WebKit is not the Safari of a phone. The reader who told us had been invited to look.
Now a [test](../services/control-room/tests/browser/old-phone.ts) takes the newest features away from the browser before the page starts, the page explains itself when it cannot
start, and we looked at it in Safari in Apple's simulator.

## What is still open

An outage that reaches over the end of a period leaves the homes with orders that ran out in the middle of the event. They are paid for what they proved, and still judged
[short](../services/dispatch/README.md). `edge` does not notice when Kafka comes back without its data, and has to be [restarted](runbooks/kafka.md). A `dispatch` that loses its
database publishes empty lists for events that are already paid. The ledger set them aside and moved no money, but that was seen by hand, and no test covers it.
