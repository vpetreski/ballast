"""Who is an operator: whoever knows the password that `./ballast up` made for this copy of the system.

There is one operator, so there is one name. A name typed at the door would look like proof in the record and be none.
"""

import hashlib
import hmac
from dataclasses import dataclass

from copilot.clock import wall_us

COOKIE = "ballast_operator"
HOURS = 12


@dataclass(frozen=True, slots=True)
class Operator:
    operator_id: str


OPERATOR = Operator("operator")


class SignIn:
    def __init__(self, password: str) -> None:
        self._password = password.encode()

    def enter(self, password: str) -> str | None:
        """A cookie for the right password. It names its own end, and dies with the password."""
        if not self._password or not hmac.compare_digest(password.encode(), self._password):
            return None
        until = wall_us() // 1_000_000 + HOURS * 3600
        return f"{until}.{self._seal(until)}"

    def who(self, cookie: str | None) -> Operator | None:
        until, _, seal = (cookie or "").partition(".")
        if not self._password or not (until.isascii() and until.isdigit() and len(until) <= 12):
            return None
        genuine = hmac.compare_digest(seal.encode(), self._seal(int(until)).encode())
        return OPERATOR if genuine and wall_us() // 1_000_000 < int(until) else None

    def _seal(self, until: int) -> str:
        return hmac.new(self._password, f"ballast operator until {until}".encode(), hashlib.sha256).hexdigest()
