"""Asks pulse about the past."""

import time
from urllib.error import URLError

from pydantic import BaseModel, ValidationError

from copilot import telemetry, web
from copilot.evidence import Result, Telemetry

TRIES = 3  # a second apart: the end of an event may not be history yet, and pulse may be starting


class Answer(BaseModel):
    query_id: str
    rows: list[tuple[int, int]]
    result_sha256: str


class Pulse:
    def __init__(self, url: str) -> None:
        self.url = url

    def ask(self, question: Telemetry) -> Result | None:
        """The answer as pulse gave it. Whether its hash is right is for the notebook to say."""
        why = ""
        for attempt in range(TRIES):
            if attempt:
                time.sleep(1)
            try:
                answer = Answer.model_validate(web.ask(self.url + question.query_id))
                return Result(answer.query_id, tuple(answer.rows), answer.result_sha256)
            except web.Refused as e:
                why = str(e)
                if e.status not in {409, 503}:  # 404: this pulse cannot be asked; 410: it no longer remembers
                    break
            except (URLError, OSError) as e:
                why = telemetry.reason(e)
            except (ValidationError, ValueError) as e:
                why = f"unreadable: {telemetry.reason(e)}"
                break
        telemetry.log("warn", "pulse did not answer", query_id=question.query_id, reason=why[:300])
        return None
