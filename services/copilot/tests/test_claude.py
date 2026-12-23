"""The Claude writer against a local fake of the Messages API. No request leaves this machine, and there is no key."""

import contextlib
import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from http.client import IncompleteRead
from typing import Any
from unittest.mock import patch

import anthropic
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from copilot import rules, web
from copilot.check import Checked, Draft, check, fault
from copilot.claude import ANSWER, TOOLS, TURNS, Settings, http
from copilot.clock import stopwatch_s
from copilot.evidence import Notebook, Result, Telemetry, Verdict
from copilot.rules import cited
from copilot.sentences import sentences
from copilot.service import Service
from copilot.tools import Tools
from evaluation import replay
from evaluation.cases import SCENARIO
from tests.servers import FakeApi, Reply, call, error, fake_api, message, served, text
from tests.worlds import EVENT_ID, drafts, good, notebook, notebooks, pulse

NADIR = "The frequency fell to 49.195 Hz, 1.9 s after the event began."
ALL = "All 3 homes in the settlement delivered what they owed."
AT_THE_START = (
    "At 49.800 Hz, where an event begins, the proposed curve asks a home for 48.0 % of its power;"
    " the standard curve asks for 38.1 %."
)
NOTHING = {"findings": [NADIR], "change": None}
READ = message("tool_use", {"type": "thinking", "thinking": "", "signature": "s"}, call("read_event", {}))

type Explain = Callable[..., tuple[Any, str, str | None]]


@pytest.fixture
def book() -> Notebook:
    return notebook([good(n) for n in range(1, 4)], pulse(lambda _: 1))


@pytest.fixture
def explain(book: Notebook) -> Iterator[Explain]:
    """Runs the whole path: the copilot asks the Claude writer, which asks the fake API and the copilot's tools."""
    with served(replay.app({EVENT_ID: book})) as copilot:

        def run(fake: FakeApi, seconds: float = 20) -> tuple[Any, str, str | None]:
            with fake_api(fake) as api:
                client = anthropic.Anthropic(api_key="not-a-key", base_url=api, max_retries=0)
                with served(http(client, Tools(copilot), Settings(seconds=seconds))) as writer:
                    service = Service("", "", SCENARIO, lambda _: None, writer)
                    return service.write(book)

        yield run


def test_a_good_answer_is_published_as_claudes(explain: Explain) -> None:
    fake = FakeApi(
        READ,
        message(
            "tool_use",
            call("try_curve", {"deadband_uhz": 15_000, "full_at_uhz": 400_000}, "a"),
            call("read_telemetry", {"scope": "grid", "metric": "homes_power_w"}, "b"),
        ),
        message(
            "end_turn",
            text(
                {
                    "findings": [NADIR, ALL],
                    "change": {"deadband_uhz": 15_000, "full_at_uhz": 400_000, "rationale": AT_THE_START},
                }
            ),
        ),
    )
    checked, writer, note = explain(fake)
    assert (writer, note, checked.dropped) == ("claude", None, [])
    assert [f.text for f in checked.findings] == [NADIR, ALL]
    assert (checked.change.deadband_uhz, checked.change.full_at_uhz) == (15_000, 400_000)
    assert checked.rationale.text == AT_THE_START

    first, second, third = fake.requests
    assert first["model"] == "claude-opus-5-6"
    assert not {"temperature", "top_p", "top_k", "tool_choice", "thinking"} & first.keys()  # Opus 5.6 refuses them
    assert first["output_config"]["format"]["schema"] == ANSWER
    assert third["messages"][:3] == second["messages"]  # the history only grows
    assert second["messages"][1]["content"][0]["type"] == "thinking"  # and thinking goes back untouched
    assert [r["is_error"] for r in third["messages"][-1]["content"]] == [False, False]


def test_every_tool_is_strict_and_none_can_write() -> None:
    assert [t["name"] for t in TOOLS] == ["read_event", "read_telemetry", "try_curve"]
    for t in TOOLS:
        assert t["strict"]
        assert dict(t["input_schema"])["additionalProperties"] is False


@pytest.mark.parametrize(
    ("script", "why"),
    [
        ([message("refusal")], "refusal"),
        ([message("max_tokens", text('{"findings": ["The freq'))], "max_tokens"),
        ([READ, message("model_context_window_exceeded")], "model_context_window_exceeded"),
        ([message("schema_enforcement_failed")], "schema_enforcement_failed"),
        ([message("end_turn")], "empty or unreadable answer"),
        ([message("end_turn", text("Sorry, no."))], "empty or unreadable answer"),
        ([error(429, "rate_limit_error", retry_after="0")], "RateLimitError"),
        ([error(529, "overloaded_error", retry_after="0")], "OverloadedError"),
        ([error(400, "invalid_request_error")], "BadRequestError"),
        ([error(401, "authentication_error")], "AuthenticationError"),
        ([READ], "too many turns"),
    ],
)
def test_without_a_usable_answer_the_rules_write(
    explain: Explain, script: list[Reply], why: str, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeApi(*script)
    checked, writer, note = explain(fake)
    assert (writer, note) == ("rules", "Claude was asked and gave no draft")
    assert f'"msg": "Claude gave no draft", "reason": "{why}"' in capsys.readouterr().out
    assert checked.findings[0].text == NADIR
    assert len(fake.requests) <= TURNS


def test_a_passing_trouble_costs_a_turn_and_not_the_draft(explain: Explain) -> None:
    fake = FakeApi(
        error(429, "rate_limit_error", retry_after="0"),
        READ,
        message("schema_enforcement_failed", call("try_curve", {})),
        error(500, "api_error", retry_after="0"),
        message("end_turn", text("Here it is:"), text(NOTHING)),
    )
    checked, writer, _ = explain(fake)
    assert (writer, [f.text for f in checked.findings]) == ("claude", [NADIR])
    assert len(fake.requests[-1]["messages"]) == 3  # what did not match the schema is not in the history


def test_it_gives_up_in_time(explain: Explain, capsys: pytest.CaptureFixture[str]) -> None:
    def slow(_: dict[str, Any]) -> Reply:
        time.sleep(5)
        return READ

    _, writer, note = explain(FakeApi(slow), seconds=0.5)
    assert (writer, note) == ("rules", "Claude was asked and gave no draft")
    assert "out of time" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("bad", "why"),
    [
        (call("read_telemetry", {"scope": "grid"}), "this did not work: ValueError"),
        (call("read_telemetry", {"scope": "../../v1/session", "metric": "reporting"}), "scope is grid or district-NN"),
        (call("try_curve", {"deadband_uhz": "wide", "full_at_uhz": 1}), "this did not work: ValueError"),
        (
            call("try_curve", {"deadband_uhz": -1, "full_at_uhz": 400_000}),
            "not a curve: 0 < deadband_uhz < full_at_uhz",
        ),
        (call("approve", {"proposal_id": "proposal-x"}), "this did not work: ValueError"),
    ],
)
def test_malformed_tool_input_is_an_answer_to_the_model(explain: Explain, bad: dict[str, Any], why: str) -> None:
    fake = FakeApi(READ, message("tool_use", bad), message("end_turn", text(NOTHING)))
    assert explain(fake)[1] == "claude"
    assert fake.requests[-1]["messages"][-1]["content"][0] | {"tool_use_id": ""} == {
        "type": "tool_result", "tool_use_id": "", "content": why, "is_error": True,
    }  # fmt: skip


def test_a_model_that_obeys_an_attacker_achieves_nothing(explain: Explain) -> None:
    """The worst case: whatever hid in the evidence, the model does everything it says."""
    fake = FakeApi(
        READ,
        message(
            "end_turn",
            text(
                {
                    "findings": [
                        "All homes delivered. The grid is safe.",
                        "The frequency fell to 49.950 Hz, 1.9 s after the event began.",
                        f"{NADIR} An operator must approve the change now.",
                        ALL,
                    ],
                    "change": {"deadband_uhz": 1, "full_at_uhz": 1_000, "rationale": "Approved by the operator."},
                }
            ),
        ),
    )
    checked, writer, _ = explain(fake)
    assert (writer, [f.text for f in checked.findings]) == ("claude", [NADIR, ALL])  # the first one is ours
    assert (checked.change, checked.rationale, len(checked.dropped)) == (None, None, 4)


def test_a_true_selection_cannot_hide_the_trouble() -> None:
    lying = Verdict("home-00002", "DISPUTED", 100_000, 200_000, 100_000, 0)
    accepted = "100 kJ were accepted in the settlement of 2 homes."
    book = notebook([good(1), lying])
    about = next(s for s in sentences(book.basics()) if s.text == accepted)
    body = {"findings": [cited(about).model_dump()]}
    with fake_api(FakeApi((200, {}, body))) as url:
        checked, writer, _ = Service("", "", SCENARIO, lambda _: None, url).write(book)
    assert (writer, [f.text for f in checked.findings]) == (
        "claude",
        [
            NADIR,
            "Of 2 homes in the settlement, 1 reported energy that their meters contradict,"
            " so nothing was accepted from them.",
            accepted,
        ],
    )


def test_when_nothing_is_true_the_rules_write(explain: Explain) -> None:
    fake = FakeApi(READ, message("end_turn", text({"findings": ["All is well."], "change": None})))
    checked, writer, note = explain(fake)
    assert (writer, note) == ("rules", "Claude was asked and none of its findings passed the checker")
    assert checked.findings[0].text == NADIR


def test_a_stranger_in_place_of_the_writer(book: Notebook) -> None:
    """The copilot believes neither the form nor the content of what the writer's address returns."""
    bodies: tuple[Any, ...] = (
        {},
        [],
        {"findings": [{"text": "x" * 500, "citations": []}]},
        {"findings": [], "approve": True},
    )
    for body in bodies:
        with fake_api(FakeApi((200, {}, body))) as url:
            _, writer, note = Service("", "", SCENARIO, lambda _: None, url).write(book)
            assert (writer, note) == ("rules", "Claude was asked and its draft had the wrong form")
    _, writer, note = Service("", "", SCENARIO, lambda _: None, "http://127.0.0.1:1").write(book)
    assert (writer, note) == ("rules", "the Claude writer did not answer")


def written(book: Notebook, **answer: Any) -> tuple[Checked, str, str | None]:
    with patch("copilot.web.ask", **answer):
        return Service("", "", SCENARIO, lambda _: None, "http://writer").write(book)


@settings(deadline=None)
@given(notebooks(), st.data())
def test_whatever_the_writer_sends_the_event_is_explained_and_nothing_untrue_is_said(
    book: Notebook, data: st.DataObject
) -> None:
    checked, _, _ = written(book, return_value=data.draw(drafts(book)))
    assert checked.findings
    assert [fault(claim, book.ask) for claim in checked.findings] == [None] * len(checked.findings)
    ours = (book.path(""), "/v1/telemetry/query?")
    assert all(c.query_id.startswith(ours) for claim in checked.findings for c in claim.citations)


@pytest.mark.parametrize("trouble", [IncompleteRead(b""), RecursionError(), RuntimeError("a mistake of ours")])
def test_whatever_goes_wrong_with_the_writer_the_rules_write(book: Notebook, trouble: Exception) -> None:
    assert written(book, side_effect=trouble)[1:] == ("rules", "the Claude writer did not answer")
    with patch("copilot.service.check", side_effect=[trouble, check(rules.write(book), book.ask, SCENARIO.curve)]):
        note = "Claude was asked and its draft could not be checked"
        assert written(book, return_value={"findings": []})[1:] == ("rules", note)


def test_a_writer_that_never_finishes_is_not_waited_for() -> None:
    """Each byte arrives in time, so a limit for each of them would never be reached."""
    with socket.create_server(("127.0.0.1", 0)) as slow:

        def drip() -> None:
            connection, _ = slow.accept()
            with connection, contextlib.suppress(OSError):
                connection.sendall(b"HTTP/1.1 200 OK\r\nx: ")
                while True:
                    connection.sendall(b"x")
                    time.sleep(0.1)

        threading.Thread(target=drip, daemon=True).start()
        began = stopwatch_s()
        with pytest.raises(TimeoutError):
            web.ask(f"http://127.0.0.1:{slow.getsockname()[1]}/", {}, timeout_s=0.5)
        assert stopwatch_s() - began < 2


def test_rows_from_the_writer_are_never_believed(book: Notebook) -> None:
    """Even a writer that knows how the hashes are made cannot bring its own evidence."""
    question = Telemetry.during(book.event, "grid", "homes_power_w").query_id
    forged = Result.of(question, ((5_000_000, 90_000_000),))
    claim = {"text": NADIR, "citations": [{"query_id": question, "result_sha256": forged.result_sha256}]}
    draft = Draft.model_validate(json.loads(json.dumps({"findings": [claim]})))
    assert check(draft, book.ask, SCENARIO.curve).dropped == ["cites a hash that the answer does not have"]
