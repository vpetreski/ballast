# An event is not settled

**What you see.** The frequency fell and came back, but nobody is paid. This is normal for about a minute: homes close their evidence only after 30 calm
seconds of island time.

**What it means.** An event passes through three hands, `pulse`, `dispatch` and `ledger`. It has stopped at one of them, and the commands below ask them in that order.

**Is anybody without power or money?** Not without power: the event is over. **There is a deadline for the money.** Evidence that has not reached Kafka
15 minutes of island time after the event closed, or after `dispatch` heard of it if that was later, counts as absent. That is final: the home loses this
event and its pay for standing ready.

## Look

```sh
curl -s -m 5 localhost:7440/v1/events | tr '{' '\n'
```

Put the id of the event into `EVENT`, and ask the other two. The last line shows how the homes are connected:

```sh
curl -s -m 5 localhost:7430/v1/events/$EVENT/deliveries | cut -c1-260; echo
curl -s -m 5 localhost:7480/v1/books; echo
curl -s -m 5 localhost:7410/v1/state; echo
```

This is what a cut on the way up looks like:

```
{"event_id":"ffc918167e1cacbb","settled":false,"deliveries":[]}
{"postings":0,...,"settled_events":0,"waiting_events":0,"parked_events":[],...}
{"armed":50,...,"gateway":{...,"streams":0,"unconfirmed":100},...,"scenario_us":192472000,...}
```

Two messages from each of 50 homes wait: its evidence, and what its meter counted. The event closed at 98,200,000, so the deadline is 998,200,000.

## Act

| What you found | Do |
|---|---|
| `pulse` does not answer | `docker start ballast-pulse-1`. It reads on where it stopped and names the event late; Kafka keeps readings for one hour. |
| `pulse` answers and lists no event | Nobody heard the homes at that moment, because `gateway` or Kafka was away. `docker start` it. The homes send their signed evidence, and `pulse` names the event from it, see [below](#an-event-that-nobody-saw). |
| the event is `OPENED` | Wait. It closes after ten calm seconds. |
| `dispatch` does not answer, or says `not found` | [Dispatch has no leader](dispatch-no-leader.md) |
| not settled, and `"streams":0` or `unconfirmed` is not 0 | The way up is cut. `docker start ballast-gateway-1`, before the deadline. |
| settled, but not in the books | The ledger is behind: [verdicts-paid](../../infra/observability/runbooks/verdicts-paid.md) |
| in `parked_events` of the books | The ledger holds another list than the manifest describes, and pays nobody. **There is no page for this**, because we could not bring it about by stopping and starting things. Change nothing, keep `./ballast logs dispatch ledger`, and call whoever maintains them. |

## How you know it is over

`dispatch` says `"settled":true`, and `settled_events` in the books has gone up by one:

```
{"event_id":"ffc918167e1cacbb","settled":true,"manifest":{"award_id":"award-1","deliveries":50,"accepted_j":5543750,...},...}
{"postings":204,...,"settled_events":1,"waiting_events":0,"parked_events":[],...}
{"armed":50,...,"gateway":{...,"streams":1,"unconfirmed":0},...,"scenario_us":203765000,...}
```

## An event that nobody saw

We stopped `gateway`, let a unit fail, and started `gateway` when all was over. `pulse` had no event until then. It named this one 18 seconds after the
start, and all 50 homes were paid, once:

```
{"msg":"event named from evidence",...,"service":"pulse",...,"event_id":"3ea3497b0909ebdc",...}
```

No deadline runs before the event has a name. But if the homes are cut off while a period ends, their orders run out in the middle of the event, and
they are judged `SHORT` for the rest ([why](../../services/dispatch/README.md)).

## If the deadline has passed

The next event met the same cut, and we left it for 15 minutes. It looks settled, and that is the trap: read the verdicts.

```
{"event_id":"5d0a4ba1e67f3817","settled":true,"manifest":{...,"deliveries":50,"accepted_j":0,...},"deliveries":[{"device_id":"home-00001","verdict":"ABSENT",...
```

All 50 homes had worked, and all 50 lost their pay for standing ready: the books of `member:home-00001` have a `PENALTY` of 182,400 for it.

The homes send their evidence when they are connected again, and `dispatch` puts it aside with the reason `late`. It proves what they did, and it changes nothing.

## Write down

The event, which of the three it was waiting for, and for how long. If homes were counted as absent because our side was away: their number and names.
