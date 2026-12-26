r"""`placeholders`: no page `dossier new` writes still holds a placeholder of its template.

A placeholder is a `<...>` text of the shipped templates, wrapped or not, or, on a decision page, a `...` cell
of the decision template. It is looked for in the pages the templates go to (WHY.md, ARCHITECTURE.md,
SECURITY.md, CONTRIBUTING.md, AGENTS.md, CHANGELOG.md, docs/user-stories.md, docs/decisions/*.md), outside
what quotes or hides text: fenced and indented code, inline code spans, HTML comments and `\<` escapes. The
yaml blocks of docs/user-stories.md are the stories themselves, so they are read; `<file>` in a `cmd:` there
is an argument of the command.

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
_FENCE = re.compile(r"^(?P<quote>(?:\s*>)*)\s*(?P<fence>`{3,}|~{3,})(?P<info>[^`]*)$")
_ITEM = re.compile(r"\s*(?:[-*+]|\d{1,9}[.)])\s")
_INDENTED = ("    ", "\t")
# A line break inside one paragraph: the next line is not blank and opens no list item, heading or table row.
_SOFT = r"\n(?![ \t]*(?:\n|[-*+] |\d{1,9}[.)] |#|\|))"
# What is not the page's own text, the leftmost first: an escape, an HTML comment, a code span.
_QUOTED = re.compile(rf"\\[\\<`]|<!--.*?-->|(?<!`)(`+)(?!`)(?:[^\n]|{_SOFT})+?(?<!`)\1(?!`)", re.DOTALL)
_WRAPPED = re.compile(rf"<(?:[^<>\n]|{_SOFT})+>")
_STORY_SPAN = re.compile(r"(`+).+?\1|`")
_COMMAND = re.compile(r"(\bcmd:.*)")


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


def _story_line(line: str) -> str:
    """Return a line of a story without its code spans and its command's file argument."""
    return _COMMAND.sub(lambda found: found[1].replace("<file>", ""), _STORY_SPAN.sub("", line))


def _outside_code(text: str, *, yaml_is_data: bool, indented: bool = True) -> Iterator[str]:
    """Yield one line per line of the page, empty where it is code (`indented`: indented blocks too)."""
    fence = info = quote = ""
    may_indent = True  # an indented code block starts after a blank line
    in_list = False
    for line in text.splitlines():
        mark = _FENCE.match(line)
        depth = mark["quote"].count(">") if mark else 0
        kept = ""
        if fence:
            closes = mark is not None and mark["fence"].startswith(fence) and not mark["info"].strip()
            if closes and depth == quote.count(">"):
                fence = ""
            elif yaml_is_data and info in {"yaml", "yml"}:
                kept = _story_line(line)
        elif mark:
            fence, info, quote = mark["fence"], mark["info"].strip(), mark["quote"]
        else:
            item = _ITEM.match(line) is not None
            if not (indented and may_indent and line.startswith(_INDENTED)) or (in_list and item):
                may_indent = not line.strip()
                if item or (line.strip() and not line.startswith(_INDENTED)):
                    in_list = item
                kept = line
        yield kept


def _written(text: str, *, yaml_is_data: bool) -> str:
    """Return the page's own words, line numbers kept: code, comments and escapes removed."""
    outside = "\n".join(_outside_code(text, yaml_is_data=yaml_is_data))
    return _QUOTED.sub(lambda found: "\n" * found[0].count("\n"), outside)


def without_code(text: str) -> list[str]:
    """Return the page's lines with fenced blocks emptied and inline code spans blanked, line numbers kept.

    Indented lines stay: a list item's own paragraph is indented too, and its text is not code.
    """
    outside = "\n".join(_outside_code(text, yaml_is_data=False, indented=False))
    # Group 1 is a code span's backticks; an escape or a comment matches without it and stays as it is.
    blank = _QUOTED.sub(lambda found: "``" + "\n" * found[0].count("\n") if found[1] else found[0], outside)
    return blank.split("\n")


def html_source(text: str) -> str:
    """Return the page without its code, HTML comments and escapes: a `<tag>` still in it is a real one."""
    outside = "\n".join(_outside_code(text, yaml_is_data=False, indented=False))
    return _QUOTED.sub(lambda found: "\n" * found[0].count("\n"), outside)


def _left(text: str, *, decision: bool) -> list[tuple[int, str]]:
    """Return each placeholder left and the line it starts on."""
    found: list[tuple[int, str]] = []
    for match in _WRAPPED.finditer(text):
        token = " ".join(match[0].split())
        if _known().fullmatch(token):
            found.append((text.count("\n", 0, match.start()) + 1, token))
    if decision:
        lines = enumerate(text.split("\n"), start=1)
        found.extend((number, "...") for number, line in lines if _ELLIPSIS.search(line))
    return sorted(found, key=lambda pair: pair[0])


def check(root: Path) -> Result:
    """Fail on each placeholder left, with its file and line."""
    pages = _pages(root)
    if not pages:
        return unknown(NAME, "no page that `dossier new` writes exists")
    findings: list[Finding] = []
    named: list[str] = []
    for page in pages:
        name = rel(root, page)
        text = _written(page.read_text(encoding="utf-8"), yaml_is_data=page == root / _STORIES)
        for number, token in _left(text, decision=page.parent == root / "docs/decisions"):
            named.append(f"{name}:{number} {token}")
            findings.append(Finding("left", name, f"line {number}: {token}"))
    if named:
        message = f"{len(named)} left, fill in or delete: " + "; ".join(named)
        return Result(NAME, Status.FAIL, message, tuple(findings))
    return ok(NAME, f"{len(pages)} page(s) hold no template placeholder")
