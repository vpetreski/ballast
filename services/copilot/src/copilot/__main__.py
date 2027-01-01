"""The wiring."""

import os
from pathlib import Path

import psycopg
import uvicorn

from copilot import store, telemetry
from copilot.api import http
from copilot.pulse import Pulse
from copilot.scenario import Scenario
from copilot.service import Service
from copilot.signin import SignIn


def main() -> None:
    env = os.environ
    dsn = psycopg.conninfo.make_conninfo(
        host=env.get("POSTGRES_HOST", "postgres"),
        port=env.get("POSTGRES_PORT", "5432"),
        dbname="copilot",
        user="copilot",
        password=env["COPILOT_DB_PASSWORD"],
    )
    with store.connect(dsn) as db:
        store.migrate(db)
    service = Service(
        dsn,
        env.get("KAFKA_BROKERS", "kafka:9092"),
        Scenario.load(Path(env.get("SCENARIO", "/scenario/island.toml"))),
        Pulse(env.get("PULSE_URL", "http://pulse:7440")).ask,
        env.get("COPILOT_CLAUDE_URL", ""),
    )
    sign_in = SignIn(env.get("COPILOT_OPERATOR_PASSWORD", ""))
    stop_telemetry = telemetry.start()
    telemetry.gauge("copilot.messages.rejected", "{message}", lambda: service.rejected)
    telemetry.log("info", "starting", writer="claude" if service.claude_url else "rules")
    host, port = "0.0.0.0", int(env.get("PORT", "7460"))  # noqa: S104 - in a container
    uvicorn.run(http(service, sign_in, stop_telemetry), host=host, port=port, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
