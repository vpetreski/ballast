"""The writer that asks Claude: `python -m copilot.claude`. The only process that sees the API key and a model's answer.

It runs beside the copilot in a network of its own, without a database, without Kafka and without any password. What it
returns is a draft, which the copilot checks like any other stranger's.
"""

import json
import os
import threading
import time
from dataclasses import dataclass
from importlib.resources import files
from typing import Any

import anthropic
import uvicorn
from anthropic.types import (
    ContentBlock,
    Message,
    MessageParam,
    OutputConfigParam,
    ToolParam,
    ToolResultBlockParam,
    ToolUseBlock,
)
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from copilot import telemetry, tools, web
from copilot.clock import stopwatch_s

TURNS = 8  # requests to the model for one event, failed ones included
SECONDS = 120.0  # for one event, from the first request to the last answer
MAX_TOKENS = 8_000  # of one answer, with its thinking

SYSTEM = files("copilot").joinpath("prompt.md").read_text()

ASK = "Explain the event."


def tool(name: str, description: str, **properties: dict[str, str]) -> ToolParam:
    return {
        "name": name,
        "description": description,
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
    }


TOOLS = [
    tool("read_event", tools.READ_EVENT),
    tool(
        "read_telemetry",
        tools.READ_TELEMETRY,
        scope={"type": "string", "description": tools.SCOPE},
        metric={"type": "string", "description": tools.METRIC},
    ),
    tool("try_curve", tools.TRY_CURVE, deadband_uhz={"type": "integer"}, full_at_uhz={"type": "integer"}),
]
CHANGE = {
    "type": "object",
    "properties": {
        "deadband_uhz": {"type": "integer"},
        "full_at_uhz": {"type": "integer"},
        "rationale": {"type": "string"},
    },
    "required": ["deadband_uhz", "full_at_uhz", "rationale"],
    "additionalProperties": False,
}
ANSWER: dict[str, object] = {
    "type": "object",
    "properties": {
        "findings": {"type": "array", "items": {"type": "string"}},
        "change": {"anyOf": [CHANGE, {"type": "null"}]},
    },
    "required": ["findings", "change"],
    "additionalProperties": False,
}


class Unusable(Exception):
    """No draft came out of it. The message says why, and a reader of the proposal may see it."""


class Proposed(BaseModel):
    deadband_uhz: int
    full_at_uhz: int
    rationale: str


class Answer(BaseModel):
    findings: list[str]
    change: Proposed | None


@dataclass(frozen=True, slots=True)
class Settings:
    model: str = "claude-opus-5-6"
    effort: str = "medium"
    seconds: float = SECONDS


class Conversation:
    """One event, one conversation, one draft."""

    def __init__(self, client: anthropic.Anthropic, ask: tools.Tools, event_id: str, settings: Settings) -> None:
        self.client, self.ask, self.event_id, self.settings = client, ask, event_id, settings
        self.citations: dict[str, list[dict[str, str]]] = {}  # of every sentence that a tool returned
        self.deadline_s = stopwatch_s() + settings.seconds
        self.messages: list[MessageParam] = [{"role": "user", "content": ASK}]

    def draft(self) -> dict[str, object]:
        why = "too many turns"
        for _ in range(TURNS):
            left_s = self.deadline_s - stopwatch_s()
            if left_s <= 0:
                raise Unusable("out of time")
            try:
                answer = self._request(left_s)
            except (anthropic.RateLimitError, anthropic.InternalServerError, anthropic.APIConnectionError) as e:
                why = type(e).__name__  # worth another turn
                time.sleep(min(pause_s(e), max(self.deadline_s - stopwatch_s(), 0)))
                continue
            except anthropic.APIError as e:
                raise Unusable(type(e).__name__) from e
            telemetry.log(
                "info",
                "model answered",
                stop_reason=answer.stop_reason,
                input_tokens=answer.usage.input_tokens,
                output_tokens=answer.usage.output_tokens,
            )
            match answer.stop_reason:
                case "tool_use":
                    # The whole answer goes back as it came: the API refuses a history with altered thinking.
                    self.messages.append({"role": "assistant", "content": answer.content})
                    self.messages.append({"role": "user", "content": self._results(answer.content)})
                    why = "too many turns"
                case "end_turn":
                    return self._cited(answer)
                case "schema_enforcement_failed":
                    why = "schema_enforcement_failed"  # thrown away; the same request can succeed the next time
                case other:  # refusal, max_tokens, model_context_window_exceeded, or something newer
                    raise Unusable(str(other))
        raise Unusable(why)

    def _request(self, left_s: float) -> Message:
        output: OutputConfigParam = {
            "effort": self.settings.effort,  # type: ignore[typeddict-item]  # the API says so if it is not one
            "format": {"type": "json_schema", "schema": ANSWER},
        }
        return self.client.messages.create(
            model=self.settings.model,
            max_tokens=MAX_TOKENS,
            system=SYSTEM,
            messages=self.messages,
            tools=TOOLS,
            output_config=output,
            timeout=left_s,
        )

    def _results(self, content: list[ContentBlock]) -> list[ToolResultBlockParam]:
        return [self._result(block) for block in content if block.type == "tool_use"]

    def _result(self, call: ToolUseBlock) -> ToolResultBlockParam:
        try:
            found = self._run(call.name, call.input)
            for sentence in found["sentences"]:
                self.citations[sentence["text"]] = sentence["citations"]
            text, wrong = json.dumps(found, separators=(",", ":")), False
        except web.Refused as e:
            text, wrong = e.why, True
        except (OSError, ValueError, TypeError, KeyError) as e:
            text, wrong = f"this did not work: {type(e).__name__}", True
        return {"type": "tool_result", "tool_use_id": call.id, "content": text, "is_error": wrong}

    def _run(self, name: str, given: dict[str, Any]) -> Any:
        match name, given:
            case "read_event", {}:
                return self.ask.read_event(self.event_id)
            case "read_telemetry", {"scope": str(scope), "metric": str(metric)}:
                return self.ask.read_telemetry(self.event_id, scope, metric)
            case "try_curve", {"deadband_uhz": int(deadband), "full_at_uhz": int(full_at)}:
                return self.ask.try_curve(self.event_id, deadband, full_at)
        raise ValueError("no such tool, or not with this input")

    def _cited(self, message: Message) -> dict[str, object]:
        texts = [block.text for block in message.content if block.type == "text"]
        try:
            answer = Answer.model_validate_json(texts[-1])
        except (IndexError, ValueError) as e:
            raise Unusable("empty or unreadable answer") from e
        return draft_of(answer, self.citations)


def draft_of(answer: Answer, citations: dict[str, list[dict[str, str]]]) -> dict[str, object]:
    """Adds to each sentence what the tools cited for it. One that no tool returned gets nothing, and is dropped."""

    def claim(text: str) -> dict[str, object]:
        return {"text": text[:400], "citations": citations.get(text, [])}

    change = answer.change
    return {
        "findings": [claim(text) for text in answer.findings[:12]],
        "change": change and {"deadband_uhz": change.deadband_uhz, "full_at_uhz": change.full_at_uhz},
        "rationale": change and claim(change.rationale),
    }


def pause_s(error: anthropic.APIError) -> float:
    """What the API asks for, or two seconds."""
    if isinstance(error, anthropic.APIStatusError):
        try:
            return max(float(error.response.headers["retry-after"]), 0)
        except KeyError, ValueError:
            pass
    return 2.0


class Order(BaseModel):
    event_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")


def http(client: anthropic.Anthropic, ask: tools.Tools, settings: Settings) -> FastAPI:
    app = FastAPI(title="ballast copilot: Claude writer", openapi_url=None)
    one_at_a_time = threading.Lock()

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok", "service": "copilot-claude"}

    @app.post("/v1/drafts")
    def drafts(order: Order) -> JSONResponse:
        with one_at_a_time:
            try:
                return JSONResponse(Conversation(client, ask, order.event_id, settings).draft())
            except Unusable as e:
                telemetry.log("warn", "no draft", event_id=order.event_id, reason=str(e))
                return JSONResponse({"error": str(e)}, status_code=502)

    return app


def main() -> None:
    settings = Settings(os.environ["COPILOT_MODEL"], os.environ["COPILOT_EFFORT"])
    # Retries are counted here, as turns: the SDK's own would multiply the time that one request may take.
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"], max_retries=0)
    app = http(client, tools.Tools(os.environ.get("COPILOT_URL", "http://copilot:7460")), settings)
    telemetry.log("info", "starting", model=settings.model, effort=settings.effort)
    host, port = "0.0.0.0", int(os.environ.get("PORT", "7461"))  # noqa: S104 - in a container
    uvicorn.run(app, host=host, port=port, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
