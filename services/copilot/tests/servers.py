"""Local HTTP servers for the tests: one that plays the Messages API, and one for any FastAPI app."""

import json
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import uvicorn
from fastapi import FastAPI

type Reply = tuple[int, dict[str, str], Any]


def message(stop_reason: str, *content: dict[str, Any]) -> Reply:
    body = {
        "id": "msg_fake",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-6",
        "content": list(content),
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 100, "output_tokens": 10},
    }
    return 200, {}, body


def error(status: int, kind: str, **headers: str) -> Reply:
    return status, headers, {"type": "error", "error": {"type": kind, "message": "from the fake"}}


def call(name: str, given: Any, call_id: str = "toolu_1") -> dict[str, Any]:
    return {"type": "tool_use", "id": call_id, "name": name, "input": given}


def text(value: Any) -> dict[str, Any]:
    return {"type": "text", "text": value if isinstance(value, str) else json.dumps(value)}


class FakeApi:
    """Answers POST /v1/messages from a script. A step may look at the request before it answers."""

    def __init__(self, *script: Reply | Callable[[dict[str, Any]], Reply]) -> None:
        self.script, self.requests = list(script), []  # type: tuple[list[Any], list[dict[str, Any]]]

    def reply(self, request: dict[str, Any]) -> Reply:
        self.requests.append(request)
        step = self.script[min(len(self.requests), len(self.script)) - 1]
        reply: Reply = step(request) if callable(step) else step
        return reply


@contextmanager
def fake_api(fake: FakeApi) -> Iterator[str]:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            status, headers, answer = fake.reply(body)
            raw = json.dumps(answer).encode()
            try:
                self.send_response(status)
                for key, value in (
                    headers | {"content-type": "application/json", "content-length": str(len(raw))}
                ).items():
                    self.send_header(key.replace("_", "-"), value)
                self.end_headers()
                self.wfile.write(raw)
            except BrokenPipeError:
                pass  # the client did not wait

        def log_message(self, *_: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()


@contextmanager
def served(app: FastAPI) -> Iterator[str]:
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    try:
        yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    finally:
        server.should_exit = True
        thread.join(5)
