"""Records the newest settled event of a running system: `python -m evaluation.record NAME`.

Reads the copilot's database and pulse, with the environment of the service. README.md, "Evaluation", has the commands.
"""

import os
import sys

from copilot import store
from copilot.evidence import METRICS, Result, Telemetry
from copilot.pulse import Pulse
from evaluation.__main__ import DISTRICTS
from evaluation.cases import SCENARIO, Recording


def main() -> None:
    dsn = f"host=127.0.0.1 port={os.environ['POSTGRES_PORT']} dbname=copilot user=copilot"
    ask = Pulse(os.environ["PULSE_URL"]).ask
    with store.connect(f"{dsn} password={os.environ['COPILOT_DB_PASSWORD']}") as db:
        book = store.notebook(db, store.settled(db)[0]["event_id"], SCENARIO, ask)
    assert book is not None  # noqa: S101 - it has a proposal, so it is complete
    questions = [Telemetry.during(book.event, scope, metric) for scope in ["grid", *DISTRICTS] for metric in METRICS]
    answers: dict[str, Result] = {q.query_id: r for q in questions if (r := ask(q)) is not None}
    Recording(book.event, sorted(book.verdicts, key=lambda v: v.device_id), answers).save(sys.argv[1])
    print(f"{sys.argv[1]}: {len(book.verdicts)} verdicts, {len(answers)} answers of pulse")


if __name__ == "__main__":
    main()
