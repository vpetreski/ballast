"""The one way to write a stored whole number in a sentence, chosen by the ending of its name.

Rounding is half up: frequency to three decimals, time and shares to one, energy and power to three significant digits.
There is only one spelling per value, so to check a number is to spell it again.
"""

import re
from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal

FIXED = {"_uhz": (1_000_000, "0.001", "Hz"), "_us": (1_000_000, "0.1", "s"), "_permille": (10, "0.1", "%")}
SCALED = {"_j": "J", "_w": "W"}
PREFIXES = ((10**9, "G"), (10**6, "M"), (10**3, "k"))

# A name is not a number, although there are digits in it.
NAME = re.compile(r"\b(?:home|district|unnamed)-[0-9a-f]+\b")
QUANTITY = re.compile(r"\d[\d.,]*(?<![.,])(?: (?:Hz|s|%|[GMk]?[JW])(?![A-Za-z]))?")


def spell(name: str, value: int) -> str:
    """`nadir_uhz`, 49195178 -> `49.195 Hz`."""
    if value < 0:
        return f"-{spell(name, -value)}"
    size = value
    for ending, (divisor, step, symbol) in FIXED.items():
        if name.endswith(ending):
            return f"{(Decimal(size) / divisor).quantize(Decimal(step), ROUND_HALF_UP):,} {symbol}"
    for ending, symbol in SCALED.items():
        if name.endswith(ending):
            return scaled(size, symbol)
    return f"{size:,}"


def scaled(size: int, symbol: str) -> str:
    drop = max(len(str(size)) - 3, 0)
    size = (size + 10**drop // 2) // 10**drop * 10**drop  # first round, then choose the prefix: 999,600 J is 1.00 MJ
    for divisor, prefix in PREFIXES:
        if size >= divisor:
            decimals = 3 - len(str(size // divisor))
            return f"{Decimal(size) / divisor:,.{max(decimals, 0)}f} {prefix}{symbol}"
    return f"{size} {symbol}"


def unsupported(text: str, numbers: Iterable[tuple[str, int]], names: Iterable[str]) -> list[str]:
    """The numbers and names in the text that none of the given ones explains."""
    said = {spell(name, abs(value)) for name, value in numbers}  # whether it rose or fell is for the sentence to say
    known = " ".join(names)
    strangers = [n for n in NAME.findall(text) if not re.search(rf"(?<![\w-]){n}(?![\w-])", known)]
    return strangers + [q for q in QUANTITY.findall(NAME.sub("", text)) if q not in said]
