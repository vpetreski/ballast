# A home and its meter disagree

**What you see.** A member asks why nothing was paid for an event. The verdict is `DISPUTED`, or the control room counts a home whose meter contradicts it.

**What it means.** Two devices measured the same energy: the battery, and a meter that does not listen to it. They differ by more than 2 %, and by more than
half a second at the home's full power. Which of them is wrong, nobody knows yet. The meter is the one that a home cannot talk into something.

**Is anybody without power or money?** Nobody is without power. This one home gets nothing for the event for now, and nothing for standing ready in that
award either. That money is not gone: its share, valued by the meter, lies in an account of its own named `held:`. All other homes are paid.

## Look

```sh
curl -s localhost:7440/v1/events | tr '{' '\n'
```

Put the id of the event into `EVENT` and the name of the home into `HOME_ID`, and see what was measured and what is held for the home:

```sh
curl -s localhost:7430/v1/events/$EVENT/deliveries | tr '{' '\n' | grep DISPUTED
curl -s localhost:7480/v1/accounts/held:$HOME_ID | tr '{' '\n'
```

```
"device_id":"home-00003","verdict":"DISPUTED","owed_j":110906,"evidence_j":166312,"metered_j":110916,"accepted_j":0},
...
"account_id":"held:home-00003","balance_micros":
"ISL":187946},"newest_entries":[
...,"kind":"AVAILABILITY","award_id":"award-1","event_id":"","amount_micros":182400,...
...,"kind":"UTILISATION","award_id":"award-1","event_id":"c9f191f01f70c528","amount_micros":5546,...
```

Is it always this home? A device that is off by the same factor each time is broken or lying; a single case may be a meter that was read badly:

```sh
docker exec ballast-postgres-1 psql -U postgres dispatch -c "select event_id, verdict, evidence_j, metered_j, round(evidence_j * 100.0 / nullif(metered_j, 0)) as percent from deliveries join events using (event_id) where device_id = '$HOME_ID' order by closed_at_us desc limit 10"
```

```
     event_id     | verdict  | evidence_j | metered_j | percent
------------------+----------+------------+-----------+---------
 c9f191f01f70c528 | DISPUTED |     166312 |    110916 |     150
```

## Act

1. Send somebody to look at both devices. On this island you are the one who goes: the lie is a switch, and `{}` turns it off. It is refused while a run is going on.

   ```sh
   curl -s -X POST localhost:7410/v1/faults -H 'content-type: application/json' -d '{}'
   ```

   ```
   {"clock_skew_device":null,"lying_device":null,"wrong_curve_share":0.0}
   ```
2. **Leave verdict and money alone.** A verdict is final, and the ledger pays only what a manifest confirms. There is no command yet that releases a held
   amount; only a corrected manifest from `dispatch` could, and `dispatch` cannot make one. Do not book by hand.

## How you know it is over

The home's next event says `DELIVERED`: ask the last query again.

```
     event_id     |  verdict  | evidence_j | metered_j | percent
------------------+-----------+------------+-----------+---------
 466a59aa1fe5c1a0 | DELIVERED |     110875 |    110916 |     100
 c9f191f01f70c528 | DISPUTED  |     166312 |    110916 |     150
```

## Write down

The event, both numbers of joules, what was found at the home, and the held amount that somebody still has to decide about.
