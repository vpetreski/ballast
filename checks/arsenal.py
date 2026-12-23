#!/usr/bin/env python3
"""The index of ideas points at real things: every link in docs/arsenal.md opens a file that contains the name written on the link."""

import re
import sys
from pathlib import Path

PAGE = Path(__file__).resolve().parent.parent / "docs/arsenal.md"
LINK = re.compile(r"\[`([^`]+)`\]\(([^)#]+)\)")


def problems(row: str) -> list[str]:
    idea, _, code, test, unless = (cell.strip() for cell in row.strip().strip("|").split("|"))
    found = [f"{idea}: says nothing about when to leave it out"] if not unless else []
    for what, cell in (("code", code), ("test", test)):
        links = LINK.findall(cell)
        if not links:
            found.append(f"{idea}: no {what}")
        for name, path in links:
            file = PAGE.parent / path
            if not file.is_file():
                found.append(f"{idea}: {path} does not exist")
            elif name not in file.read_text():
                found.append(f"{idea}: {path} does not contain {name!r}")
    return found


def main() -> int:
    rows = [line for line in PAGE.read_text().splitlines() if line.startswith("| **")]
    bad = [p for row in rows for p in problems(row)] or ([] if rows else ["docs/arsenal.md has no rows"])
    print("\n".join(bad) or f"arsenal: {len(rows)} ideas, each with its code and its test")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
