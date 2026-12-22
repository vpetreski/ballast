"""The HTTP side. README.md lists the routes."""

from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

import psycopg
from fastapi import APIRouter, Cookie, Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException as HttpError

from copilot import decisions, signin, store, telemetry
from copilot.check import Change, Citation, Claim
from copilot.evidence import Notebook, Result
from copilot.scenario import Curve
from copilot.sentences import sentences
from copilot.service import Service
from copilot.signin import Operator, SignIn


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    service: Literal["copilot"] = "copilot"


class Decision(BaseModel):
    outcome: decisions.Outcome
    operator_id: str
    reason: str


class Proposal(BaseModel):
    proposal_id: str
    event_id: str
    findings: list[Claim]
    change: Change | None
    rationale: Claim | None
    writer: Literal["rules", "claude"]
    note: str | None  # why it was not Claude, although Claude was asked
    dropped: int  # claims that the checker refused
    decision: Decision | None


class Answer(BaseModel):
    """The form of pulse: ask `query_id` again, and compare the hash."""

    query_id: str
    rows: list[tuple[str | int, int]]
    result_sha256: str

    @classmethod
    def of(cls, result: Result) -> Answer:
        return cls(query_id=result.query_id, rows=list(result.rows), result_sha256=result.result_sha256)


class Said(BaseModel):
    text: str
    citations: list[Citation]


class Evidence(BaseModel):
    """What a tool returns: answers, and what may be said about them."""

    answers: list[Answer]
    sentences: list[Said]


class Person(BaseModel):
    operator_id: str


class Password(BaseModel):
    password: str = Field(max_length=200)


class Verdict(BaseModel):
    outcome: decisions.Outcome
    reason: str = Field(default="", max_length=500)


def database(request: Request) -> Iterator[store.Db]:
    with store.connect(request.app.state.service.dsn) as db:
        yield db


Db = Annotated[store.Db, Depends(database)]


def notebook(event_id: str, request: Request, db: Db) -> Notebook:
    service: Service = request.app.state.service
    found = store.notebook(db, event_id, service.scenario, service.ask_pulse)
    if found is None:
        raise HTTPException(404, "no such event, or it is not settled yet")
    return found


def same_page(request: Request) -> None:
    """Another page in the operator's browser must not press our buttons, not even one from another port."""
    origin = request.headers.get("origin")
    if origin is not None and urlsplit(origin).netloc != request.headers.get("host"):
        raise HTTPException(403, "this came from another page")
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
        raise HTTPException(415, "send JSON")


def operator(request: Request, ballast_operator: Annotated[str | None, Cookie()] = None) -> Operator:
    sign_in: SignIn = request.app.state.sign_in
    person = sign_in.who(ballast_operator)
    if person is None:
        raise HTTPException(401, "only a signed-in operator can do this")
    return person


About = Annotated[Notebook, Depends(notebook)]
SignedIn = Annotated[Operator, Depends(operator)]
routes = APIRouter()


@routes.get("/healthz")
def healthz(request: Request) -> Health:
    if not request.app.state.service.healthy:
        raise HTTPException(503, "Kafka or the database does not answer")
    return Health()


@routes.get("/v1/proposals")
def proposals(db: Db) -> list[Proposal]:
    return [Proposal(**row) for row in store.proposals(db)]


# For the operator.


@routes.post("/v1/session", dependencies=[Depends(same_page)])
def enter(given: Password, request: Request, response: Response) -> Person:
    sign_in: SignIn = request.app.state.sign_in
    cookie = sign_in.enter(given.password)
    if cookie is None:
        raise HTTPException(401, "wrong password")
    # Not `secure`: this is http://localhost, where some browsers would then drop it.
    response.set_cookie(signin.COOKIE, cookie, max_age=signin.HOURS * 3600, httponly=True, samesite="strict")
    return Person(operator_id=signin.OPERATOR.operator_id)


@routes.get("/v1/session")
def who(person: SignedIn) -> Person:
    return Person(operator_id=person.operator_id)


@routes.post("/v1/proposals/{proposal_id}/decision", dependencies=[Depends(same_page)])
def decide(proposal_id: str, given: Verdict, person: SignedIn, db: Db) -> Decision:
    try:
        made = decisions.decide(db, person, proposal_id, given.outcome, given.reason)
    except decisions.No as e:
        raise HTTPException(e.status, e.why) from None
    telemetry.log("info", "decided", proposal_id=proposal_id, outcome=made["outcome"])
    return Decision(**made)


# For the tools of a model. They only read.


@routes.get("/v1/events")
def events(db: Db) -> list[dict[str, Any]]:
    return store.settled(db)


@routes.get("/v1/events/{event_id}/evidence")
def basics(about: About) -> Evidence:
    return evidence(about, about.basics())


@routes.get("/v1/events/{event_id}/evidence/telemetry")
def asked_pulse(about: About, scope: str, metric: str) -> Evidence:
    metrics = [metric, "reporting"] if metric == "homes_power_w" else [metric]  # a sum needs to know of how many
    try:
        results = [r for r in (about.telemetry(scope, m) for m in metrics) if r is not None]
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    if len(results) < len(metrics):
        raise HTTPException(503, "pulse has no answer to this; do without it")
    return evidence(about, results)


@routes.get("/v1/events/{event_id}/evidence/curve")
def curve(about: About, deadband_uhz: int, full_at_uhz: int) -> Evidence:
    result = about.curve(Curve(deadband_uhz, full_at_uhz))
    if result is None:
        raise HTTPException(422, "not a curve: 0 < deadband_uhz < full_at_uhz")
    return evidence(about, [result])


# Where a citation leads.


@routes.get("/v1/evidence/{event_id}/{question:path}")
def cited(about: About, question: str) -> Answer:
    result = about.ask(about.path(question))
    if result is None:
        raise HTTPException(404, "no such question")
    return Answer.of(result)


def evidence(about: Notebook, results: list[Result]) -> Evidence:
    """The answers, and every sentence that rests on one of them, alone or together with what is known anyway."""
    known = [r for r in about.basics() if r not in results]
    return Evidence(
        answers=[Answer.of(r) for r in results],
        sentences=[
            Said(
                text=s.text,
                citations=[Citation(query_id=r.query_id, result_sha256=r.result_sha256) for r in s.cites],
            )
            for s in sentences([*results, *known])
            if any(r in results for r in s.cites)
        ],
    )


async def refused(_: Request, e: Exception) -> JSONResponse:
    """Every refusal has the form {"error": "why"}."""
    match e:
        case HttpError():
            return JSONResponse({"error": e.detail}, e.status_code)
        case RequestValidationError():
            where = ", ".join(".".join(str(part) for part in error["loc"]) for error in e.errors()[:3])
            return JSONResponse({"error": f"not a valid request: {where}"}, 422)
    telemetry.log("error", "the database is away", reason=telemetry.reason(e))
    return JSONResponse({"error": "cannot answer at the moment"}, 503)


def explain_refusals(app: FastAPI) -> None:
    for kind in (HttpError, RequestValidationError, psycopg.OperationalError):
        app.add_exception_handler(kind, refused)


def http(service: Service, sign_in: SignIn, at_end: Callable[[], None]) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        service.start()
        yield
        service.stop()
        at_end()  # here, because uvicorn dies of the signal that stopped it and nothing after it would run

    app = FastAPI(title="ballast copilot", lifespan=lifespan)
    app.state.service, app.state.sign_in = service, sign_in
    app.include_router(routes)
    explain_refusals(app)
    return app
