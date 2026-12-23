# The copilot has no explanation

**What you see.** An event is over, and the control room shows no explanation for it, or a very short one.

**What it means.** The copilot explains an event once, when every verdict and a manifest that matches them are there. Before that it says nothing on purpose:
the half that arrived first could be the good half.

**Is anybody without power or money?** No. Nothing waits for the copilot. Only a proposal to change the curve comes later.

## Look

```sh
curl -s -m 5 -w ' %{http_code}\n' localhost:7460/healthz
curl -s localhost:7480/v1/books; echo
curl -s -m 5 localhost:7460/v1/proposals | grep -oE '"(event_id|text|writer|note)":("[^"]*"|null)' | head -8
```

The copilot was stopped during an event:

```
 000
{"postings":406,...,"settled_events":3,"waiting_events":0,"parked_events":[],...}
```

## Act

| What you found | Do |
|---|---|
| the copilot does not answer | `docker start ballast-copilot-1`. It explains everything it missed. |
| 503 | It cannot reach Kafka or PostgreSQL: `./ballast logs --tail 3 copilot`, then [Kafka is down](kafka.md) or `docker start ballast-postgres-1` |
| 200, and the event is not settled | That is the reason: [An event is not settled](event-not-settled.md) |
| 200, the event is settled, and the database `copilot` was lost | Nothing. It goes on with the next event, and explains and asks nothing twice. What it had said is kept in the topic `copilot.proposals.v1` for 90 days. |
| there is one, but it says little | `./ballast logs copilot` says `pulse did not answer`. The sentences are true, the ones that need telemetry are missing. An explanation is never written again. |

## How you know it is over

The first command says 200, and the newest explanation is about your event:

```
{"status":"ok","service":"copilot"} 200
{"postings":406,...,"settled_events":3,"waiting_events":0,"parked_events":[],...}
"event_id":"e4b6a93c0ad72b34"
"text":"The frequency fell to 49.125 Hz, 2.4 s after the event began."
"text":"At 49.125 Hz the frequency stayed above 48.800 Hz, where the grid starts to cut customers off."
"text":"In the last full second before the lowest frequency the 50 homes heard gave 188 kW: they answered in time."
...
```

The third sentence is the one that is missing when `pulse` was away.

## Write down

The event, and why the explanation was late. For one that stayed short: what `GET /v1/telemetry/query` of `pulse` says about that minute, because the
explanation does not.
