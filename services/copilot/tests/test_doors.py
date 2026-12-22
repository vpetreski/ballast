"""What comes in from Kafka, and who may come in over HTTP."""

from collections.abc import Callable

import pytest
from ballast.dispatch.v1.dispatch_pb2 import (
    DELIVERY_VERDICT_DELIVERED,
    DELIVERY_VERDICT_UNSPECIFIED,
    DeliveryManifest,
    DeliveryVerified,
)
from ballast.grid.v1.grid_pb2 import (
    GRID_EVENT_KIND_UNDERFREQUENCY,
    GRID_EVENT_PHASE_CLOSED,
    GRID_EVENT_PHASE_OPENED,
    GridEvent,
)
from fastapi.testclient import TestClient
from google.protobuf.message import Message
from hypothesis import given
from hypothesis import strategies as st

from copilot import clock, inbox, signin
from copilot.api import http
from copilot.evidence import Event, Verdict
from copilot.service import Service
from copilot.signin import SignIn
from evaluation.cases import SCENARIO


def closed() -> GridEvent:
    return GridEvent(
        event_id="d2047b8d40e36d40", kind=GRID_EVENT_KIND_UNDERFREQUENCY, phase=GRID_EVENT_PHASE_CLOSED,
        opened_at_us=5, nadir_at_us=6, closed_at_us=7, nadir_uhz=49_000_000, rocof_uhz_per_s=-1,
    )  # fmt: skip


def verified() -> DeliveryVerified:
    return DeliveryVerified(event_id="e", device_id="home-00001", owed_j=1, verdict=DELIVERY_VERDICT_DELIVERED)


def changed[M: Message](message: M, **fields: object) -> bytes:
    for name, value in fields.items():
        setattr(message, name, value)
    return message.SerializeToString()


def test_good_messages_become_rows() -> None:
    kind, row = inbox.event(changed(closed()), "") or (None, {})
    assert (kind, row["nadir_uhz"]) == (Event, 49_000_000)
    assert inbox.event(changed(closed(), phase=GRID_EVENT_PHASE_OPENED), "") is None
    kind, row = inbox.verdict(changed(verified()), "")
    assert (kind, row["verdict"], row["event_id"]) == (Verdict, "DELIVERED", "e")


@pytest.mark.parametrize(
    ("read", "raw"),
    [
        (inbox.event, changed(closed(), event_id="../../v1/session")),
        (inbox.event, changed(closed(), nadir_at_us=8)),
        (inbox.event, changed(closed(), kind=7)),
        (inbox.verdict, changed(verified(), device_id="home-00001:5\nhome-00002")),  # would forge a line of the hash
        (inbox.verdict, changed(verified(), device_id="")),
        (inbox.verdict, changed(verified(), accepted_j=-1)),
        (inbox.verdict, changed(verified(), verdict=DELIVERY_VERDICT_UNSPECIFIED)),
        (inbox.verdict, changed(verified(), verdict=99)),
        (inbox.manifest, changed(DeliveryManifest(event_id="e", deliveries=1), deliveries_sha256="x")),
        (inbox.clock, b""),
    ],
)
def test_bad_messages_are_refused(read: Callable[[bytes, str], object], raw: bytes) -> None:
    with pytest.raises(ValueError):  # noqa: PT011 - the reasons are for the table `rejected`
        read(raw, "")


PASSWORD = "correct horse"  # noqa: S105


@given(st.text(max_size=100))
def test_only_the_password_opens(guess: str) -> None:
    sign_in = SignIn(PASSWORD)
    assert (sign_in.enter(guess) is None) == (guess != PASSWORD)
    assert sign_in.who(guess) is None
    assert SignIn("").enter(guess) is None  # no password was made: nobody comes in, not even with an empty one


def test_a_cookie_ends_and_cannot_be_prolonged(monkeypatch: pytest.MonkeyPatch) -> None:
    sign_in = SignIn(PASSWORD)
    cookie = sign_in.enter(PASSWORD)
    assert cookie is not None
    until, seal = cookie.split(".")
    assert sign_in.who(cookie) == signin.OPERATOR
    assert sign_in.who(f"{int(until) + 1}.{seal}") is None
    assert SignIn("another password").who(cookie) is None
    monkeypatch.setattr(signin, "wall_us", lambda: clock.wall_us() + signin.HOURS * 3600 * 10**6)
    assert sign_in.who(cookie) is None


@pytest.fixture
def browser() -> TestClient:
    """Without a database: everything here must be refused before one is needed."""
    service = Service("host=127.0.0.1 port=1", "", SCENARIO, lambda _: None, "")
    return TestClient(http(service, SignIn(PASSWORD), lambda: None), base_url="http://localhost:7400")


DECISION = "/v1/proposals/proposal-x/decision"


def test_a_decision_needs_an_operator(browser: TestClient) -> None:
    answer = browser.post(DECISION, json={"outcome": "APPROVED"})
    assert (answer.status_code, answer.json()) == (401, {"error": "only a signed-in operator can do this"})
    assert browser.post("/v1/session", json={"password": "wrong"}).status_code == 401
    assert browser.get("/v1/session").status_code == 401

    entered = browser.post("/v1/session", json={"password": PASSWORD}, headers={"origin": "http://localhost:7400"})
    assert entered.json() == {"operator_id": "operator"}
    cookie = entered.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=strict" in cookie
    assert browser.get("/v1/session").status_code == 200
    assert browser.post(DECISION, json={"outcome": "APPROVED"}).status_code == 503  # and now the database is needed


def test_another_page_cannot_use_the_operators_cookie(browser: TestClient) -> None:
    browser.post("/v1/session", json={"password": PASSWORD})
    for origin in ("http://evil.example", "http://localhost:3000", "null"):  # localhost:3000 is "same site"
        answer = browser.post(DECISION, json={"outcome": "APPROVED"}, headers={"origin": origin})
        assert (answer.status_code, answer.json()) == (403, {"error": "this came from another page"})
    form = browser.post(DECISION, content='{"outcome":"APPROVED"}', headers={"content-type": "text/plain"})
    assert form.status_code == 415
