"""The few numbers of scenario/island.toml that this service refers to, as whole numbers."""

import tomllib
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Curve:
    """No response within the deadband, then a straight line to full power."""

    deadband_uhz: int
    full_at_uhz: int

    def asked_permille(self, nominal_uhz: int, frequency_uhz: int) -> int:
        """The share of a home's power at this frequency, rounded down like conformance/vectors/droop.json."""
        span = self.full_at_uhz - self.deadband_uhz
        below = min(max(nominal_uhz - self.deadband_uhz - frequency_uhz, 0), span)
        return 1000 * below // span


@dataclass(frozen=True, slots=True)
class Scenario:
    nominal_uhz: int
    open_below_uhz: int
    close_above_uhz: int
    first_cut_uhz: int
    curve: Curve

    @classmethod
    def load(cls, path: Path) -> Scenario:
        s = tomllib.loads(path.read_text(), parse_float=Decimal)

        def uhz(hz: Decimal) -> int:
            return int(hz * 1_000_000)

        return cls(
            nominal_uhz=uhz(s["grid"]["nominal_hz"]),
            open_below_uhz=uhz(s["detector"]["open_below_hz"]),
            close_above_uhz=uhz(s["detector"]["close_above_hz"]),
            first_cut_uhz=uhz(max(s["shedding"]["stages_hz"])),
            curve=Curve(uhz(s["droop"]["deadband_hz"]), uhz(s["droop"]["full_at_hz"])),
        )
