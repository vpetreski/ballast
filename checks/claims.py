#!/usr/bin/env python3
"""No published number without a measurement behind it.

checks/claims.toml lists sentences of the published pages and where each number in them comes from: a report, a page of notes
of one service, or the scenario. This script renders each value again and compares. On the front page it goes further: every number there must
belong to such a sentence, so nobody can add one by hand.
"""

import json
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STRICT = ("README.md",)  # pages on which every number needs a claim
NUMBER = re.compile(r"(?<![\w.#/-])\d[\d,]*(?:\.\d+)?(?![\w/-])")
NOT_PROSE = re.compile(r"```.*?```|`[^`\n]*`|(?<=\])\([^)]*\)|<[^>]+>|^\s*\d+\.\s", re.DOTALL | re.MULTILINE)


def value(source: str) -> object:
    """`reports/sweep.json#cases.B.nadir_hz`, or `services/pulse/README.md` for a claim that quotes what stands there."""
    name, _, path = source.partition("#")
    text = (ROOT / name).read_text()
    if not path:
        return text
    found = json.loads(text) if name.endswith(".json") else tomllib.loads(text)
    for key in path.split("."):
        found = found[int(key)] if isinstance(found, list) else found[key]
    return found


def problems(claim: dict, pages: dict[str, str]) -> list[str]:
    where, says = claim["page"], " ".join(claim["says"].split())
    if says not in pages[where]:
        return [f"{where} no longer says: {says}"]
    found, start = [], 0
    for wanted in claim["from"]:
        if quoted := wanted.get("quote"):
            if " ".join(quoted.split()) not in " ".join(str(value(wanted["source"])).split()):
                found.append(f"{wanted['source']} does not say: {quoted}")
            shown = wanted["shown"]
        else:
            shown = format(value(wanted["source"]) * wanted.get("times", 1), wanted.get("as", "g"))
        at = says.find(shown, start)
        if at < 0:
            found.append(f"{where}: {wanted['source']} gives {shown}, which is not (or not in this order) in: {says}")
        else:
            start = at + len(shown)
    return found


def bare_numbers(page: str, text: str, covered: list[str]) -> list[str]:
    for says in covered:
        text = text.replace(says, " ")
    return [f"{page}: no claim for {n!r} in: ...{text[max(m.start() - 50, 0) : m.end() + 30]}..." for m in NUMBER.finditer(text) if (n := m.group())]


def main() -> int:
    file = tomllib.loads((ROOT / "checks/claims.toml").read_text())
    claims, words = file["claim"], file["not_a_measurement"]
    names = {c["page"] for c in claims} | set(STRICT)
    raw = {name: (ROOT / name).read_text() for name in names}
    pages = {name: " ".join(text.split()) for name, text in raw.items()}
    bad = [p for c in claims for p in problems(c, pages)]
    for page in STRICT:
        plain = " ".join(NOT_PROSE.sub(" ", raw[page]).split())
        covered = [" ".join(NOT_PROSE.sub(" ", c["says"]).split()) for c in claims if c["page"] == page] + words
        bad += bare_numbers(page, plain, sorted(covered, key=len, reverse=True))
    print("\n".join(bad) or f"claims: {len(claims)} sentences agree with their sources, and the front page has no other number")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
