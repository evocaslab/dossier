"""Helpers shared by the checks: results, Markdown fences and headings, front matter, dates."""

import datetime as dt
import os
import re
import shutil
from pathlib import Path

import yaml

from dossier.model import Result, Status, as_map, parse_yaml

FENCE = re.compile(r"^\s*(```|~~~)")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
LINK = re.compile(r"(?<!!)\[(?:!\[[^\]]*\]\([^)]*\)|[^\]])*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_IMAGE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_REF_DEF = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*<?([^\s>]+)>?")
_HTML_ATTR = re.compile(r"""\b(?:href|src)\s*=\s*["']([^"']+)["']""")
_SRCSET = re.compile(r"""\bsrcset\s*=\s*["']([^"']+)["']""")


def link_targets(line: str) -> list[str]:
    """Every link target on one line: inline and image links, reference definitions, HTML attributes."""
    found: list[str] = LINK.findall(line)
    found.extend(_IMAGE.findall(line))
    found.extend(_REF_DEF.findall(line))
    found.extend(_HTML_ATTR.findall(line))
    srcsets: list[str] = _SRCSET.findall(line)
    for srcset in srcsets:
        found.extend(item.split()[0] for item in srcset.split(",") if item.strip())
    return found


def which(root: Path, command: str) -> str | None:
    """`shutil.which` for a command run in `root`: one with a folder in it is looked up there."""
    return shutil.which(str(root.resolve() / command) if "/" in command else command)


class UnsafeTargetError(ValueError):
    """A file to write is not a file of the repo."""


def writable(root: Path, path: Path) -> None:
    """Refuse `path` when its links lead out of `root` or into `.git`; a link inside the repo is fine."""
    base = Path(os.path.realpath(root))
    real = Path(os.path.realpath(path))
    if not real.is_relative_to(base) or ".git" in (part.lower() for part in real.relative_to(base).parts):
        msg = f"{rel(root, path)} leads out of the repo or into .git; not written"
        raise UnsafeTargetError(msg)


def ok(check: str, message: str) -> Result:
    """Return an `ok` line."""
    return Result(check, Status.OK, message)


def fail(check: str, message: str) -> Result:
    """Return a `fail` line."""
    return Result(check, Status.FAIL, message)


def unknown(check: str, message: str) -> Result:
    """Return an `unknown` line: the check could not tell; never a pass."""
    return Result(check, Status.UNKNOWN, message)


def not_applicable(check: str, message: str) -> Result:
    """Return an `n-a` line: there was nothing for the check to check; never a pass."""
    return Result(check, Status.NOT_APPLICABLE, message)


def today() -> dt.date:
    """Today's date in UTC; tests pin it."""
    return dt.datetime.now(dt.UTC).date()


def parse_date(text: str) -> dt.date | None:
    """Parse a `YYYY-MM-DD` date; None when it is not a real date."""
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        return None


def strip_fences(text: str) -> list[str]:
    """Lines of `text` outside fenced code blocks."""
    out: list[str] = []
    fenced = False
    for line in text.splitlines():
        if FENCE.match(line):
            fenced = not fenced
        elif not fenced:
            out.append(line)
    return out


def front_matter(text: str) -> tuple[dict[object, object] | None, str]:
    """Split a `---` YAML front matter block from the body; None when absent or not a mapping."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None, text
    for i, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            try:
                data = parse_yaml("\n".join(lines[1:i]))
            except yaml.YAMLError:
                return None, text
            body = "\n".join(lines[i + 1 :])
            return as_map(data), body
    return None, text


def headings(text: str, level: int) -> list[str]:
    """Titles of the headings of exactly `level` outside fences, in order."""
    out: list[str] = []
    for line in strip_fences(text):
        m = HEADING.match(line)
        if m and len(m.group(1)) == level:
            out.append(m.group(2))
    return out


def sections(text: str, level: int) -> list[tuple[str, str]]:
    """(title, body) per heading of `level`; a body runs to the next heading of that level or higher."""
    out: list[tuple[str, list[str]]] = []
    fenced = False
    for line in text.splitlines():
        if FENCE.match(line):
            fenced = not fenced
        m = None if fenced else HEADING.match(line)
        if m and len(m.group(1)) <= level:
            if len(m.group(1)) == level:
                out.append((m.group(2), []))
            else:
                out.append(("", []))
            continue
        if out:
            out[-1][1].append(line)
    return [(title, "\n".join(body)) for title, body in out if title]


def yaml_blocks(lines: list[str]) -> list[str]:
    """Contents of fenced ```yaml blocks in `lines`."""
    out: list[str] = []
    inside = False
    is_yaml = False
    current: list[str] = []
    for line in lines:
        if FENCE.match(line):
            if not inside:
                is_yaml = line.strip().lstrip("`~").strip() in {"yaml", "yml"}
                current = []
            elif is_yaml:
                out.append("\n".join(current))
            inside = not inside
            continue
        if inside:
            current.append(line)
    return out


def rel(root: Path, path: Path) -> str:
    """`path` relative to `root`, for messages."""
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)
