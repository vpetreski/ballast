# An award is not armed

**What you see.** `armed` in `localhost:7410/v1/state` is lower than the number of homes, or `dispatch` says `ARMING` and not `ARMED` for longer than a minute.

**What it means.** `market` has sold power for a period, and the homes have not all confirmed the order to stand ready for it. Either there is no award,
or `dispatch` has not planned it, or the orders do not reach the homes.

**Is anybody without power or money?** Not yet. **But this is the page to hurry with:** the homes only help if they were armed before. If the largest unit fails now,
customers are cut off. We tried it with no home armed: relays cut off 80 MW, a fifth of the island, two seconds after the unit failed.

## Look

Put the id of the award into `AWARD`, for example `AWARD=award-1`:

```sh
curl -s -m 5 localhost:7410/v1/state; echo
curl -s -m 5 localhost:7470/v1/awards; echo
curl -s -m 5 localhost:7430/v1/awards/$AWARD; echo
```

Here the way to the homes is cut, and there is still time:

```
{"armed":0,...,"gateway":{...,"streams":0,...},"homes":50,...,"scenario_us":105889000,...}
[{"award_id":"award-1","period":1,"period_start_us":0,"period_end_us":14400000000,"awarded_w":190000,...}]
{"award_id":"award-1","status":"ARMING",...,"asked_w":190000,"confirmed_w":0,"committed_w":190000,"failed_homes":0}
```

## Act

| What you found | Do |
|---|---|
| no award for this period | See who does not answer: `forecast` (7450) and `market` (7470) at `/healthz`. `forecast` waits until it has heard from the homes, so 0 streams is a reason too: `docker start ballast-gateway-1`. |
| an award, and `dispatch` says `not found` or nothing | [Dispatch has no leader](dispatch-no-leader.md) |
| `ARMING`, 0 streams, no failed homes yet | `docker start ballast-gateway-1`, **at once**. After 35 seconds without an answer a home counts as failed. |
| `ARMING`, a few failed homes | Nothing: `dispatch` moves their share to others by itself ([how](../../services/dispatch/README.md#how-it-works)). |
| `ARMING`, all homes failed | Repair the way to the homes, so that the next period is safe. **This period stays without them**, see below. |

A home that failed once is not taken into this award again, even when it is back and healthy. The next award takes it in. No command changes that, and no
restart does. Tell the operator of the grid that the power that was sold is not there until `period_end_us`.
This is what it looks like, with everything healthy again:

```
{"armed":0,...,"gateway":{...,"streams":1,...},"homes":50,...}
{"award_id":"award-1","status":"ARMING",...,"asked_w":0,"confirmed_w":0,"committed_w":0,"failed_homes":50}
```

We ran the island on to the next period: all 50 homes were armed for `award-2` within a second after `award-1` had ended.

## How you know it is over

`dispatch` says `ARMED`, and all homes are armed:

```
{"armed":50,...,"gateway":{...,"streams":1,...},"homes":50,...,"scenario_us":122252000,...}
{"award_id":"award-1","status":"ARMED",...,"asked_w":190000,"confirmed_w":190000,"committed_w":190000,"failed_homes":0}
```

## Write down

The award, from when to when it was not covered, how many watts were missing (`awarded_w` minus `confirmed_w`), and whether a unit failed in that time.
