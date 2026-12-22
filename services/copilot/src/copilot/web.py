"""JSON over HTTP to the two or three places this service talks to. The addresses come from the environment only."""

import json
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
    data = None if body is None else json.dumps(body).encode()
    request = Request(url, data, {"content-type": "application/json"})  # noqa: S310 - never a URL from a message
    try:
        with _opener.open(request, timeout=timeout_s) as response:
            raw = response.read(MOST_BYTES + 1)
    except HTTPError as e:
        with e:
            raise Refused(e.code, reason(e.read(10_000))) from None
    if len(raw) > MOST_BYTES:
        raise ValueError(f"more than {MOST_BYTES} bytes")
    return json.loads(raw)


def reason(raw: bytes) -> str:
    try:
        return str(json.loads(raw)["error"])[:300]
    except ValueError, KeyError, TypeError:
        return "no reason given"
