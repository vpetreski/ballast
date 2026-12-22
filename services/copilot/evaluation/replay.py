"""The copilot's evidence routes over the recorded events: `python -m evaluation.replay PORT`.

For tests, and for asking a model about the recorded events through the same tools as in a running system.
"""

import sys
from dataclasses import asdict
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException

from copilot import api
from copilot.evidence import Notebook
from evaluation.cases import CASES


def app(books: dict[str, Notebook]) -> FastAPI:
    replay = FastAPI()

    @replay.get("/v1/events")
    def events() -> list[dict[str, Any]]:
        return [asdict(book.event) for book in books.values()]

    def notebook(event_id: str) -> Notebook:
        if event_id not in books:
            raise HTTPException(404, "no such event, or it is not settled yet")
        return books[event_id]

    replay.include_router(api.routes)
    replay.dependency_overrides[api.notebook] = notebook
    api.explain_refusals(replay)
    return replay


if __name__ == "__main__":
    uvicorn.run(
        app({case.event_id: case.book() for case in CASES}),
        host="127.0.0.1",
        port=int(sys.argv[1]),
        log_level="warning",
    )
