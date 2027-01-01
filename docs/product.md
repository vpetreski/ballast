# Product

What Ballast is for, who it is for, what was left out, and how the work was led.

## The problem, for people

| Who | What they have | What they need |
|---|---|---|
| **Grid operator** | a second to replace a power station | a number they can plan with, and proof afterwards |
| **Family with a battery** | 10 kWh that stand idle most evenings | to earn a little, never to sit in the dark, and to understand the bill |
| **The company in between** | a promise to the first, a contract with the second | to know what it can promise, and to survive an audit |

They want different things. The operator wants as much power as possible, the family wants a full battery, and the company earns by promising more. The product is
mostly the honest border between them: a floor that no order can cross, a promise that is kept nine times in ten, and a bill that can be recomputed.

## What it promises

1. **To the operator:** what was sold is there, without any of our servers. If it was not, you will read by whom and how much.
2. **To the family:** a fifth of your battery is always yours. You are paid once, for what your own meter saw. Every amount on the statement shows its calculation.
3. **To the company:** the books balance to the last millionth and can be rebuilt from the record.

## How we would know that it works

| Measure | Target | Today |
|---|---|---|
| Customers cut off when the largest unit fails | 0 | 0, simulated |
| Share of evening promises kept | 90 % | 83.5 % in one invented year; the reason is in the [forecast](../services/forecast/README.md) |
| Homes paid twice or not at all | 0 | 0, in tests that kill the services |
| Events explained without a wrong sentence | all | 6 of 6 recorded events; far too few to be a measure |
| From a clean clone to a running system | one command | one command |

The second row is red. It stays in the table, because a product review without a red row is a presentation.

## What was left out, and why

| Left out | Reason |
|---|---|
| A phone app | The family needs one page they trust, not ten screens |
| Trading energy | A second product with other customers and other risks |
| Letting the assistant act | One step would have nobody who is responsible for it: [0009](adr/0009-proved-sentences.md) |
| A real cloud deployment | It would prove that a card was charged: [0010](adr/0010-one-computer.md) |
| Voltage and power lines | It needs a model of the network, and this model has one frequency for the island |
| Selling more than the P10 | It would earn more with our tariff. That is a fault of the tariff: [0008](adr/0008-sell-the-p10.md) |

## In which order it was built, and why that order

1. **The number that could kill the idea.** Before any service, a page of arithmetic: does it matter whether the homes or the cloud decide? If the difference had
   been small, there would be no project. It is the difference between a fifth of the island and nobody, and the range in which it is *not* was found the same day.
2. **A walking skeleton.** One stand-in program played all ten services and sent valid messages through a real Kafka, from the trip to the payment. The end-to-end
   test existed before the first service and ran for every merge.
3. **The services, side by side.** Each replaced its stand-in. Contracts, scenario and ports had one owner, so ten pieces of work did not need ten meetings.
4. **What crosses them:** failures caused on purpose, traces, limits of memory, attacks.
5. **What people read:** last, because until then it would have been about intentions.

## Definition of done

The list every service had to meet is in [`building.md`](building.md#done-means). Two of its lines did most of the work: *killed at any moment, it loses nothing and doubles
nothing, and a test shows it*, and *every number comes from a command written next to it*.

## Risks we knew about

| Risk | What we did |
|---|---|
| Nine languages, nobody can review all of it equally well | shared examples that every copy of a rule must reproduce, independent reviews, and [0001](adr/0001-many-languages.md), which says what a real team should do |
| A nice picture that is wrong | two physics models that share no code; the page draws only what the model says |
| Numbers that flatter | every number on the front page, and some on other pages, are checked against their source by [`checks/`](../checks) |
| The assistant says something false in good English | it cannot write facts |
