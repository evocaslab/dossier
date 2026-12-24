"""`placeholders`: no page `dossier new` writes still holds a placeholder of its template.

A placeholder is a `<...>` text of the shipped templates, or a `...` cell of the decision template. It is
looked for in the pages the templates go to (WHY.md, ARCHITECTURE.md, SECURITY.md, CONTRIBUTING.md,
AGENTS.md, CHANGELOG.md, docs/user-stories.md, docs/decisions/*.md), outside code: fenced and indented blocks
and inline spans quote text. The yaml blocks of docs/user-stories.md are the stories themselves, so they are
read.

It cannot check that what replaced a placeholder is true or useful.
"""

import re
from collections.abc import Iterator
from functools import cache
from importlib.resources import files
from pathlib import Path

from dossier import config
from dossier.model import Finding, Result, Status
from dossier.util import ok, rel, unknown

NAME = "placeholders"
_STORIES = Path("docs/user-stories.md")
_TOKEN = re.compile(r"<[^<>\n]+>")
_VARIABLE = re.compile(r"\$\{?[a-z_]+\}?")
_ELLIPSIS = re.compile(r"\|\s*\.\.\.\s*(?=\|)|^- (?:Good|Bad): \.\.\.\s*$")
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})([^`]*)$")
_SPAN = re.compile(r"(`+).+?\1")
_INDENTED = ("    ", "\t")


@cache
def _known() -> re.Pattern[str]:
    """Match any `<...>` text of the Markdown templates, whatever `new` put for a `$variable` inside it."""
    found: set[str] = set()
    for pairs in config.TEMPLATES.values():
        for template, _ in pairs:
            if template.endswith(".md"):
                text = files("dossier").joinpath("templates", template).read_text(encoding="utf-8")
                found.update(_TOKEN.findall(text))
    patterns = (r"[^<>\n]+?".join(map(re.escape, _VARIABLE.split(token))) for token in sorted(found))
    return re.compile("|".join(patterns))


def _pages(root: Path) -> list[Path]:
    """Return the existing destinations of the Markdown templates."""
    pages: list[Path] = []
    for pairs in config.TEMPLATES.values():
        for template, dest in pairs:
            if not template.endswith(".md"):
                continue
            if "{id}" in dest:
                folder = (root / dest).parent
                pages.extend(p for p in sorted(folder.glob("*.md")) if p.name.lower() != "readme.md")
            elif (root / dest).is_file():
                pages.append(root / dest)
    return pages


def _written_lines(text: str, *, yaml_is_data: bool) -> Iterator[tuple[int, str]]:
    """Lines that are the page's own words, numbered from 1, inline code removed."""
    fence = info = ""
    may_indent = True  # an indented code block starts after a blank line
    for number, line in enumerate(text.splitlines(), start=1):
        mark = _FENCE.match(line)
        if fence:
            if mark and mark[1].startswith(fence) and not mark[2].strip():
                fence = ""
            elif yaml_is_data and info in {"yaml", "yml"}:
                yield number, line
        elif mark:
            fence, info = mark[1], mark[2].strip()
        elif not (may_indent and line.startswith(_INDENTED)):
            may_indent = not line.strip()
            yield number, _SPAN.sub("", line)


def _left(line: str) -> list[str]:
    """Return the placeholders on one line."""
    tokens: list[str] = _TOKEN.findall(line)
    found = [token for token in tokens if _known().fullmatch(token)]
    if _ELLIPSIS.search(line):
        found.append("...")
    return found


def check(root: Path) -> Result:
    """Fail on each placeholder left, with its file and line."""
    pages = _pages(root)
    if not pages:
        return unknown(NAME, "no page that `dossier new` writes exists")
    findings: list[Finding] = []
    named: list[str] = []
    for page in pages:
        name = rel(root, page)
        lines = _written_lines(page.read_text(encoding="utf-8"), yaml_is_data=page == root / _STORIES)
        for number, line in lines:
            for token in _left(line):
                named.append(f"{name}:{number} {token}")
                findings.append(Finding("left", name, f"line {number}: {token}"))
    if named:
        message = f"{len(named)} left, fill in or delete: " + "; ".join(named)
        return Result(NAME, Status.FAIL, message, tuple(findings))
    return ok(NAME, f"{len(pages)} page(s) hold no template placeholder")
