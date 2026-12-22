# Building a Ballast service

Everything a service must respect, on one page. The contracts in `contracts/` and the numbers in `scenario/island.toml`
win over this page; this page wins over habit.

## The story every service takes part in

1. **edge** simulates the island and the homes. **gateway** connects them to Kafka.
2. **forecast** says how much power the fleet can promise. **market** sells it: one award.
3. **dispatch** turns the award into one signed order per home. Each home checks it, stores it and acknowledges.
4. The largest unit trips. Every home reacts to the frequency it measures itself. No cloud service is asked.
5. **pulse** sees the fall in live telemetry and names the event. **dispatch** compares each home's signed evidence with
   its independent meter and publishes one verdict per home, then a manifest.
6. **ledger** pays from the verdicts, balanced to the last millionth. **members** shows the statement. **copilot** explains
   the event with citations and may propose a change; only a signed-in person can approve it.
7. **control-room** shows all of it.

## Rules

- **Your directory is yours**: `services/<name>/` with its code, tests, `Dockerfile`, `compose.yaml` and `README.md`.
  Root files, `contracts/`, `scenario/`, `conformance/`, `infra/` and `skeleton/` belong to the integrator. If one of
  them is wrong, say so in your report; do not edit it.
- **Time.** Scenario time is microseconds since the scenario began, from `sim.clock.v1`:
  `scenario = anchor_scenario_us + (wall - anchor_wall) * speed_milli / 1000`. Business rules use scenario time only.
  Timeouts, retries and leases use the wall clock. Read clocks in one adapter; nothing else may call "now".
- **Integers across borders.** Microhertz, watts, joules, millionths of a currency unit. No float leaves a service.
- **Assume every message arrives twice, late, or out of order with other topics.** Handling one twice must change nothing.
  Unknown fields are kept or ignored, never an error. A message that can never succeed goes to a table or topic you own
  with the reason, and is counted; it never blocks the ones behind it.
- **State and message together.** A service that writes a database row and a message about it uses an outbox.
- **Your database is yours**: database `<name>`, user `<name>`, password `<NAME>_DB_PASSWORD`, host `postgres`.
  Schema changes are versioned migrations, applied on start.
- **Signatures** cover the exact `payload` bytes of `common.v1.Signed`. Verify before parsing. Keys: `infra/identity/`.
- **Prove shared logic** against `conformance/vectors/` when you use it (droop, event id, manifest, trip).
- **Scale.** `BALLAST_HOMES` homes are simulated (50 in the quick test, 10,000 in the full run). One home's share of the award
  is `awarded_mw / homes.count` from the scenario, so the money and the curve per home do not depend on the number simulated.

## Interface to the platform

| What | How |
|---|---|
| Kafka | `KAFKA_BROKERS` (default `kafka:9092`), consumer group = service name, topics exist already |
| Compression | send `gzip` or nothing; the broker stores `gzip` in every topic, so that is what you read |
| Health | `GET /healthz` returns 200 and `{"status":"ok","service":"<name>"}` once it can do its job |
| Metrics, traces, logs | OpenTelemetry over OTLP to `OTEL_EXPORTER_OTLP_ENDPOINT`; silent when the variable is unset |
| Trace context | W3C `traceparent` in a Kafka header of that name; a new process step links to it |
| Logs | one JSON object per line on standard output: `ts`, `level`, `service`, `msg`, plus fields |
| Stop | on SIGTERM finish the current message, commit, exit within 10 s |
| Container | runs as a non-root user, read-only root filesystem, no secret in the image, builds for arm64 and amd64 |

| Service | Port | HTTP interface (JSON) |
|---|---|---|
| control-room | 7400 | the web page |
| edge | 7410 | `GET /v1/state` (homes, armed, frequency); `POST /v1/trips` `{"case":"A\|B\|C","speed":1}` |
| gateway | 7420, gRPC 7421 | health only; devices use `gateway.v1.DeviceGatewayService` over mutual TLS |
| dispatch | 7430 | `GET /v1/awards/{id}`, `GET /v1/events/{id}/deliveries` |
| pulse | 7440 | `GET /v1/grid`, `GET /v1/grid/stream` (server-sent events), `GET /v1/events`, `GET /v1/telemetry/query` |
| forecast | 7450 | `GET /v1/forecast` |
| copilot | 7460 | `GET /v1/proposals`, `POST /v1/proposals/{id}/decision` |
| market | 7470 | `GET /v1/awards` |
| ledger | 7480 | `GET /v1/books`, `GET /v1/accounts/{id}` |
| members | 7490 | `GET /v1/statements/{device}`, `GET /statements/{device}` (page) |

`services/<name>/compose.yaml` holds only your service. Paths in it start at the repository root, and the host port is
`"127.0.0.1:${BALLAST_PORTS:-74}30:7430"` so that several copies can run side by side:

    BALLAST_PROJECT=ballast-mine BALLAST_PORTS=175 ./ballast up

## Done means

1. Your service replaces its stand-in and `./ballast up && ./ballast test` is green from clean.
2. Unit tests, at least one property-based test of the rule that matters most, and an integration test against real Kafka
   (and PostgreSQL if you use it). Formatter, linter and the strictest type checks of the language: clean.
3. Killed at any moment and started again, it loses nothing and doubles nothing, and a test shows it.
4. `README.md` answers, in this order: what it does in two sentences; why this language fits; how it works, with one diagram;
   the hard part and the code that solves it; how to run and test only this module; what it deliberately does not do.
5. Every number in the README comes from a command written next to it. Nothing is claimed that no test shows.
6. The code is small and plain. No framework feature, layer or option without a use today. Comments say why, not what.
