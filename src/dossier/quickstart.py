"""The README quick start, run: opt-in, for a CI job in a clean checkout, never a commit hook.

A fenced shell block directly after a `<!-- dossier:run -->` line is run, line by line, in the repo root. An
unmarked block is never run, and a marker inside another fenced block is only documentation. A marked block
must be safe to run: no sudo, no secrets, no deploy. The first failing line fails the run and is printed.
"""

import subprocess
from dataclasses import dataclass
from pathlib import Path

from dossier import util
from dossier.model import Result, Status

NAME = "quickstart"
MARKER = "<!-- dossier:run -->"
README = "README.md"
TIMEOUT = 300.0
SHELLS = frozenset({"", "bash", "sh", "shell", "console", "zsh"})
_TAIL = 40


class QuickstartError(Exception):
    """A marker that cannot be run as written; the message names the line to fix."""


@dataclass(frozen=True)
class Block:
    """One marked block: the README line of its marker and the commands to run, in order."""

    line: int
    commands: tuple[str, ...]


def _commands(body: list[str]) -> tuple[str, ...]:
    """Join backslash continuations, drop blank lines and comments, strip a leading `$ ` prompt."""
    out: list[str] = []
    pending = ""
    for raw in body:
        text = raw.strip()
        if not pending and (not text or text.startswith("#")):
            continue
        if not pending and text.startswith("$ "):
            text = text[2:].strip()
        if text.endswith("\\"):
            pending += text[:-1].strip() + " "
            continue
        out.append((pending + text).strip())
        pending = ""
    if pending.strip():
        out.append(pending.strip())
    return tuple(out)


def _fence_after(lines: list[str], start: int) -> int:
    """Index of the opening fence after the marker at `start` (blank lines allowed), or raise."""
    i = start + 1
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i >= len(lines) or not util.FENCE.match(lines[i]):
        msg = f"line {start + 1}: {MARKER} is not followed by a fenced code block"
        raise QuickstartError(msg)
    return i


def parse(text: str) -> list[Block]:
    """Every marked block of a README. A marker inside a fenced block is skipped."""
    lines = text.splitlines()
    blocks: list[Block] = []
    fence = ""
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        match = util.FENCE.match(lines[i])
        if fence:
            if match and match.group(1) == fence and stripped == fence:
                fence = ""
        elif stripped == MARKER:
            marker = i
            open_at = _fence_after(lines, marker)
            opener = lines[open_at].strip()
            ticks = util.FENCE.match(lines[open_at])
            assert ticks is not None  # noqa: S101 (_fence_after matched it)
            mark = ticks.group(1)
            lang = opener.removeprefix(mark).strip().split(maxsplit=1)[0:1]
            if (lang[0] if lang else "") not in SHELLS:
                msg = f"line {marker + 1}: the marked block is `{lang[0]}`, not a shell block"
                raise QuickstartError(msg)
            close = next((j for j in range(open_at + 1, len(lines)) if lines[j].strip() == mark), None)
            if close is None:
                msg = f"line {marker + 1}: the marked block is never closed"
                raise QuickstartError(msg)
            blocks.append(Block(marker + 1, _commands(lines[open_at + 1 : close])))
            i = close
        elif match:
            fence = match.group(1)
        i += 1
    return blocks


def _tail(text: str) -> str:
    lines = text.rstrip().splitlines()
    return "\n".join(lines[-_TAIL:])


def _fail(block: Block, command: str, why: str, output: str) -> Result:
    message = f"README line {block.line}: `{command}` {why}"
    if output.strip():
        message += "\n" + _tail(output)
    return Result(NAME, Status.FAIL, message)


def run(root: Path, *, timeout: float = TIMEOUT) -> Result:
    """Run every marked block of `root`/README.md; stop at the first failing line and print it."""
    readme = root / README
    if not readme.is_file():
        return util.unknown(NAME, f"no {README}")
    try:
        blocks = parse(readme.read_text(encoding="utf-8"))
    except QuickstartError as exc:
        return util.unknown(NAME, str(exc))
    count = 0
    for block in blocks:
        for command in block.commands:
            count += 1
            try:
                done = subprocess.run(  # noqa: S603 (the README's own marked line, run on purpose)
                    ["bash", "-c", command],  # noqa: S607
                    cwd=root,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                out = exc.stdout if isinstance(exc.stdout, str) else ""
                return _fail(block, command, f"timed out after {timeout:g}s", out)
            if done.returncode:
                return _fail(block, command, f"failed with exit {done.returncode}", done.stdout + done.stderr)
    if not count:
        return util.unknown(NAME, f"no {MARKER} block with a command in {README}")
    return util.ok(NAME, f"{count} command(s) in {len(blocks)} marked block(s) ran")
