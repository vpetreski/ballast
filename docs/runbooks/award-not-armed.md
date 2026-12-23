# An award is not armed

**What you see.** `armed` in `localhost:7410/v1/state` is lower than the number of homes, or `dispatch` says `ARMING` and not `ARMED` for longer than a minute.

**What it means.** `market` has sold power for a period, and the homes have not all confirmed the order to stand ready for it. Either there is no award,
or `dispatch` has not planned it, or the orders do not reach the homes.

**Is anybody without power or money?** Not yet. **But this is the page to hurry with:** the homes only help if they were armed before. If the largest unit fails now,
customers are cut off. We tried it with no home armed: relays cut off 80 MW, a fifth of the island, about two seconds after the unit failed.

## Look

Put the id of the award into `AWARD`, for example `AWARD=award-1`:

```sh
curl -s -m 5 localhost:7410/v1/state; echo
curl -s -m 5 localhost:7470/v1/awards; echo
curl -s -m 5 localhost:7430/v1/awards/$AWARD; echo
```

Here the way to the homes had been cut for a minute and a half:

```
{"armed":0,...,"gateway":{...,"streams":0,...},"homes":50,...,"scenario_us":110697000,...}
[{"award_id":"award-1","period":1,"period_start_us":0,"period_end_us":14400000000,"awarded_w":190000,...}]
{"award_id":"award-1","status":"ARMING",...,"asked_w":190000,"confirmed_w":0,"committed_w":190000,"failed_homes":0}
```

## Act

| What you found | Do |
|---|---|
| no award for this period | See who does not answer: `forecast` (7450) and `market` (7470) at `/healthz`. `forecast` waits until it has heard from the homes, so 0 streams is a reason too: `docker start ballast-gateway-1`. |
| an award, and `dispatch` says `not found` or nothing | [Dispatch has no leader](dispatch-no-leader.md) |
| `ARMING`, 0 streams | `docker start ballast-gateway-1`. Nothing else: `dispatch` gives up nobody while more than half of the homes are silent, and asks all of them again every 20 seconds. |
| `ARMING`, 1 stream or more, some homes silent | Nothing. `dispatch` moves their share to others, and asks them again once they answer ([how](../../services/dispatch/README.md#how-it-works)). |
| `failed_homes` is not 0 | Those homes refused the order or reported a fault, and stay out until the next award. Look at them. If `asked_w` stays below `awarded_w`, tell the operator of the grid how much is missing. |

## How you know it is over

`dispatch` says `ARMED`, and all homes are armed. After those one and a half minutes it was the same award, one second after `gateway` had started:

```
{"armed":50,...,"gateway":{...,"streams":1,...},"homes":50,...,"scenario_us":122285000,...}
{"award_id":"award-1","status":"ARMED",...,"asked_w":190000,"confirmed_w":190000,"committed_w":190000,"failed_homes":0}
```

## Write down

The award, from when to when it was not covered, how many watts were missing (`awarded_w` minus `confirmed_w`), and whether a unit failed in that time.
