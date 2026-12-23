# observability

Shows one event on its way through every service: who saw the frequency fall, who had been armed, who judged, who paid, and how long each
step took. It is off unless asked for: after a plain `./ballast up` no service sends anything and none of this runs.

    ./ballast up --observe && ./ballast test
    ./ballast trace                  # the newest event as text; or give it the id of an event or an award
    open http://127.0.0.1:7401       # the same with charts, and the health of the services

Shortened, 50 homes:

    event f16d2ea114997743, under award-1   2026-12-22 23:11:19 UTC

         after       took  service    trace     step
       1.832 s    11.0 ms  forecast   cbec3b2c  publish forecast
       5.295 s    12.4 ms  market     8e8bab50  hold auction
       5.847 s    99.1 ms  dispatch   5c147b63  arm award
       5.966 s     1.6 ms  gateway              route order x 50
       5.968 s     1.2 ms  edge                 accept order x 50
       6.014 s             dispatch             "award armed"  confirmed_w=190000
      52.085 s     0.1 ms  pulse      2295b580  grid event opened
      59.054 s     0.0 ms  pulse      4cd6717d  grid event closed
      64.567 s     5.9 ms  dispatch   2cbec49f  settle event
      64.578 s    25.3 ms  ledger     d6ecdb59  settle
      64.786 s    17.9 ms  members    64bbb058  project batch
      64.888 s     6.8 ms  copilot    1eeab156  explain event

## How it works

```mermaid
flowchart LR
  S[services] -->|"OTLP: traces, metrics, logs"| C[Collector]
  O["standard output of edge, forecast,<br/>copilot and members"] -->|Docker's log driver| C
  K[Kafka] -->|"consumer lag"| C
  C --> T[(Tempo<br/>traces)] & P[(Prometheus<br/>metrics, alerts)] & L[(Loki<br/>logs)]
  T & P & L --> G[Grafana<br/>:7401, read only]
  G --> R[./ballast trace]
```

**One story, many traces.** An order may be given hours before the event it is for, and one event ends in thousands of verdicts. A single trace
would be open for hours and too big to read. So every step of the story is a trace of its own with a *link* to the step that caused it; the
links travel as `traceparent` in the Kafka headers. [`story.py`](story.py) starts at the steps that name the id and follows the links, back to the
causes and on to the effects. One gap in the chain is deliberate: the stream to a home carries no trace context, because a home is not part of
our tracing. Its step is found by the award it is about.

**One address, two protocols.** The services read the standard variable `OTEL_EXPORTER_OTLP_ENDPOINT`, but edge speaks OTLP over gRPC and all others over
HTTP, on another port. [`compose.yaml`](compose.yaml) gives each the address it understands. It is read only with `--observe`.

**The same numbers for nine languages.** Rate, errors and duration are counted from the spans in the collector, so no service has to count them itself.

## Why this set

Three stores and a collector are many parts for a laptop. Each is here because one of the questions needs it: links between traces
(Tempo's query language can search by link), rates and alerts (Prometheus), what a service said about an id (Loki). The all-in-one image
`grafana/otel-lgtm` holds the same parts, but it asks for more than 1 GB and has neither the consumer lag nor the span metrics set up. Docker's own
log driver replaces an agent that would need the Docker socket, which is as good as root on the machine.

## Promises and alerts

| Promise, 99 % | Broken when |
|---|---|
| [`orders-answered`](runbooks/orders-answered.md) | some order has waited more than ten seconds for the home's answer |
| [`verdicts-paid`](runbooks/verdicts-paid.md) | some verdict has waited more than ten seconds for the ledger |
| [`evidence-kept`](runbooks/evidence-kept.md) | a message took more than a second from the home's stream into Kafka |

[`alerts.yaml`](alerts.yaml) warns by burn rate over two windows each: 1 h and 5 min for a page, 6 h and 30 min for a ticket. The
[fourth alert](runbooks/message-refused.md) has no budget: any refused message is one too many. The rules have their own tests:

    docker run --rm -v "$PWD/infra/observability:/o:ro" -w /o --entrypoint promtool prom/prometheus:v3.17.0 test rules alerts.test.yaml

## What it costs

`./ballast memory` reads the kernel's own numbers. The sum of all peaks, file cache included, against a target of 3,072 MiB: three quarters of what
Docker Desktop takes by default on a laptop with 8 GB. Rounded to hundreds; two runs differ by up to 300 MiB, and the exact numbers of the
last one are in `reports/`.

| | 50 homes | 10,000 homes |
|---|---:|---:|
| `./ballast up` | 1,500 MiB | 2,800 MiB |
| `./ballast up --observe` | 2,200 MiB | 3,700 MiB, **over the target** |

`python3 checks/traces.py` fails if a service that handles an award or an event is missing from the traces, or a link is.

## What it deliberately does not do

- **Keep anything.** The data is in the containers and goes with `./ballast down`. There is no object storage and no replica.
- **Wake anybody.** The alerts fire in Prometheus and show on the health dashboard. There is no Alertmanager, because there is nobody on call.
- **Sample.** Every span is kept, 20,000 for one event with 10,000 homes. A real fleet would keep all of a few events and a fraction of the rest.
- **Let anybody in.** Grafana is anonymous and read-only, and it and the log intake (7424) listen on 127.0.0.1. The stores have no port at all.
- **Watch the watcher.** If the collector dies, the services go on and drop their telemetry; `./ballast status` shows it.
