"""JSON over HTTP to the two or three places this service talks to. The addresses come from the environment only."""

import json
import threading
from queue import Empty, SimpleQueue
from typing import Any
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

MOST_BYTES = 2_000_000
_opener = build_opener(ProxyHandler({}))  # these are neighbours; a proxy of the host must not see them


class Refused(Exception):
    """The other side answered, and the answer was no."""

    def __init__(self, status: int, why: str) -> None:
        super().__init__(f"{status}: {why}")
        self.status, self.why = status, why


def ask(url: str, body: object = None, timeout_s: float = 10) -> Any:
    """The answer, or an exception, in this time altogether. A socket's own limit begins again with every byte."""
    done: SimpleQueue[tuple[bytes, Exception | None]] = SimpleQueue()

    def fetch() -> None:
        try:
            done.put((_fetch(url, body, timeout_s), None))
        except Exception as e:  # noqa: BLE001 - it is raised again where somebody waits for it
            done.put((b"", e))

    threading.Thread(target=fetch, daemon=True).start()
    try:
        raw, error = done.get(timeout=timeout_s)
    except Empty:
        raise TimeoutError(f"no answer in {timeout_s:g} s") from None
    if error is not None:
        raise error
    return json.loads(raw)


def _fetch(url: str, body: object, timeout_s: float) -> bytes:
    data = None if body is None else json.dumps(body).encode()
    request = Request(url, data, {"content-type": "application/json"})  # noqa: S310 - never a URL from a message
    try:
        with _opener.open(request, timeout=timeout_s) as response:
            raw: bytes = response.read(MOST_BYTES + 1)
    except HTTPError as e:
        with e:
            raise Refused(e.code, reason(e.read(10_000))) from None
    if len(raw) > MOST_BYTES:
        raise ValueError(f"more than {MOST_BYTES} bytes")
    return raw


def reason(raw: bytes) -> str:
    try:
        return str(json.loads(raw)["error"])[:300]
    except ValueError, KeyError, TypeError:
        return "no reason given"
