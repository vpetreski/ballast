#!/usr/bin/env python3
"""Every link inside the repository leads somewhere: the file exists, and so does the heading or the line."""

import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
HERE = "https://github.com/vpetreski/ballast"
LINK = re.compile(r"\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)|(?:href|src|srcset)=\"([^\"]+)\"")
FENCE = re.compile(r"^(```|~~~).*?^\1", re.MULTILINE | re.DOTALL)


def anchors(text: str) -> set[str]:
    """The ids GitHub gives to headings, and the ones written by hand."""
    found, counts = set(re.findall(r"(?:id|name)=\"([^\"]+)\"", text)), {}
    for heading in re.findall(r"^#{1,6}\s+(.+?)\s*#*$", FENCE.sub("", text), re.MULTILINE):
        plain = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", re.sub(r"<[^>]+>", "", heading))
        slug = re.sub(r"[^\w\- ]", "", plain.lower()).replace(" ", "-")
        n = counts.get(slug, 0)
        counts[slug] = n + 1
        found.add(f"{slug}-{n}" if n else slug)
    return found


def problem(page: Path, target: str) -> str | None:
    inside = target.startswith((f"{HERE}/blob/main/", f"{HERE}/tree/main/"))
    if inside:
        target = "/" + target.split("/main/", 1)[1]
    elif re.match(r"[a-z][a-z0-9+.-]*:", target):
        return None
    name, _, anchor = unquote(target).partition("#")
    path = page if not name else (ROOT / name.lstrip("/") if name.startswith("/") else page.parent / name).resolve()
    if not path.is_relative_to(ROOT) or not path.exists():
        return "no such file"
    if anchor and path.is_file():
        text = path.read_text()
        if line := re.fullmatch(r"L(\d+)(?:-L(\d+))?", anchor):
            return None if int(line[2] or line[1]) <= text.count("\n") + 1 else "no such line"
        if path.suffix == ".md" and anchor not in anchors(text):
            return "no such heading"
    return None


def main() -> int:
    listed = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "*.md"], cwd=ROOT, capture_output=True, text=True, check=True)
    pages = [ROOT / p for p in listed.stdout.splitlines() if (ROOT / p).is_file()]
    wrong, count = [], 0
    for page in pages:
        for a, b in LINK.findall(FENCE.sub("", page.read_text())):
            count += 1
            if why := problem(page, a or b):
                wrong.append(f"{page.relative_to(ROOT)}: {a or b}: {why}")
    print("\n".join(wrong) or f"links: {count} in {len(pages)} pages, none broken")
    return bool(wrong or not count)


sys.exit(main())
