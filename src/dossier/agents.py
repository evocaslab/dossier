"""`agents`: what the agent files (AGENTS.md, CLAUDE.md) name still exists.

Three rules, each a finding with file and line:

- a dead path: a relative Markdown link, or a path in backticks whose first folder exists, that is not there;
- a dead command: a `just <recipe>` the nearest justfile does not have, or a `scripts/...` path that is
  missing, or is run directly without the executable bit;
- a contradiction (a warning, not a failure): a nested AGENTS.md states another gate command or `Test layers:`
  value than the AGENTS.md above it.

Files are only read: no command runs, not even `just`. Paths that `.gitignore` covers are not expected to
exist. A path in another repo (`~/...`, a URL, `owner/repo`) is not checked, nor is a name the text
attributes to another repo (`HQ`, `~/`, "another repo" next to it).
"""

import fnmatch
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from dossier import config, wiring
from dossier.model import Result
from dossier.util import FENCE, HEADING, LINK, fail, not_applicable, ok, unknown

NAME = "agents"
_AGENT_FILES = ("AGENTS.md", "CLAUDE.md")
# Folders that hold other people's files, generated copies or deliberately broken examples.
_SKIP_DIRS = frozenset(
    {".git", ".venv", ".worktrees", "worktrees", "node_modules", "target", "dist", "fixtures", "templates"}
)
_SPAN = re.compile(r"(?<!`)`([^`\n]+)`(?!`)")
_SPLIT = re.compile(r"&&|\|\||\||;")
_ENV = re.compile(r"^[A-Za-z_]\w*=")
_RECIPE_NAME = re.compile(r"^[A-Za-z_][\w-]*$")
_SCRIPT = re.compile(r"^(?:\./)?scripts/[\w./-]+$")
_PATH = re.compile(r"^(?:\./|\.\./)*\.?[\w-][\w.-]*(?:/\.?[\w-][\w.-]*)*/?$")
_PLACEHOLDER = re.compile(r"YYMMDD|YYYY|X\.Y\.Z|\.\.\.")
_SCHEMES = re.compile(r"^[a-z][a-z0-9+.-]*:", re.IGNORECASE)
_LINE_SUFFIX = re.compile(r"(?::\d+)+$")
_ELSEWHERE = re.compile(r"\bHQ\b|~/|\b(?:an)?other repo\b")
_BEFORE, _AFTER = 80, 40
# Words that stand for "any name" in examples such as `just x-y`.
_EXAMPLES = frozenset({"x", "x-y"})
_KEY_LINE = re.compile(r"^(?:[-*]\s+)?\**(Gate|Test layers)\**\s*:\**\s*(.+?)\s*$")


@dataclass(frozen=True)
class _Token:
    line: int
    text: str
    kind: str  # "link", "span" (inline code) or "fence" (a line of a code block)
    elsewhere: bool = False  # the words around it name another repo


class _Ignore:
    """The `.gitignore` files of a repo, read as folders are asked about; negations are not applied."""

    def __init__(self, root: Path) -> None:
        self.root: Path = root
        self._patterns: dict[Path, list[str]] = {}

    def _of(self, folder: Path) -> list[str]:
        if folder not in self._patterns:
            path = folder / ".gitignore"
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines() if path.is_file() else []
            self._patterns[folder] = [
                ln.strip().rstrip("/")
                for ln in lines
                if ln.strip() and not ln.lstrip().startswith(("#", "!"))
            ]
        return self._patterns[folder]

    def __call__(self, path: Path) -> bool:
        """Whether `path` (inside the root, present or not) is covered."""
        if not path.is_relative_to(self.root):
            return False
        parts = path.relative_to(self.root).parts
        for depth in range(len(parts)):
            rest = parts[depth:]
            for pattern in self._of(self.root.joinpath(*parts[:depth])):
                anchored = "/" in pattern
                names = ("/".join(rest[: n + 1]) for n in range(len(rest))) if anchored else rest
                if any(fnmatch.fnmatch(name, pattern.lstrip("/")) for name in names):
                    return True
        return False


def agent_files(root: Path) -> list[Path]:
    """AGENTS.md and CLAUDE.md files of this repo: not ignored ones, not those of a clone inside it."""
    ignored = _Ignore(root)
    found: list[Path] = []
    for folder, dirs, files in os.walk(root):
        here = Path(folder)
        dirs[:] = sorted(
            d
            for d in dirs
            if d not in _SKIP_DIRS and not (here / d / ".git").exists() and not ignored(here / d)
        )
        found.extend(here / name for name in _AGENT_FILES if name in files)
    return sorted(found, key=lambda p: (len(p.parts), p))


def _elsewhere(before: str, line: str, start: int, end: int) -> bool:
    joined = f"{before} {line}"
    offset = len(before) + 1
    around = joined[max(0, offset + start - _BEFORE) : offset + end + _AFTER]
    return _ELSEWHERE.search(around) is not None


def _tokens(text: str) -> Iterator[_Token]:
    fenced = False
    before = ""
    for number, line in enumerate(text.splitlines(), start=1):
        if FENCE.match(line):
            fenced = not fenced
        elif fenced:
            yield _Token(number, line.strip(), "fence")
        else:
            for span in _SPAN.finditer(line):
                away = _elsewhere(before, line, span.start(), span.end())
                yield _Token(number, span[1].strip(), "span", away)
            targets: list[str] = LINK.findall(_SPAN.sub("", line))
            for target in targets:
                yield _Token(number, target, "link")
        before = line


def _commands(text: str) -> Iterator[list[str]]:
    for segment in _SPLIT.split(text.split(" #", maxsplit=1)[0].removeprefix("$ ")):
        words = segment.split()
        while words and (_ENV.match(words[0]) or words[0] == "env"):
            words = words[1:]
        if words:
            yield words


def _justfile_dir(start: Path, root: Path) -> Path | None:
    for folder in (start, *start.parents):
        if any((folder / name).is_file() for name in wiring.JUSTFILES):
            return folder
        if folder == root:
            break
    return None


def _exists(target: str, here: Path, root: Path) -> Path | None:
    for base in (here, root):
        path = base / target
        if path.exists():
            return path
    return None


def _link_problem(target: str, here: Path, root: Path, ignored: _Ignore) -> str:
    path = target.partition("#")[0].partition("?")[0]
    if not path or _SCHEMES.match(path) or path.startswith(("/", "~", "<")):
        return ""
    dest = Path(os.path.normpath(here / path))
    if not dest.is_relative_to(root) or dest.exists() or ignored(dest):
        return ""
    return f"dead link `{target}`"


def _path_problem(text: str, here: Path, root: Path, ignored: _Ignore) -> str:
    target = _LINE_SUFFIX.sub("", text.partition("#")[0])
    if "/" not in target or not _PATH.match(target) or _PLACEHOLDER.search(target):
        return ""
    clean = target.removeprefix("./")
    first = clean.split("/")[0]
    # Without this, `owner/repo`, `origin/main` and MIME types would all read as dead paths.
    if first != ".." and not ((here / first).is_dir() or (root / first).is_dir()):
        return ""
    if _exists(clean, here, root) or ignored(here / clean) or ignored(root / clean):
        return ""
    if first == ".." and not Path(os.path.normpath(here / clean)).is_relative_to(root):
        return ""
    return f"dead path `{text}`"


def _script_problem(word: str, *, run: bool, here: Path, root: Path, ignored: _Ignore) -> str:
    if not _SCRIPT.match(word) or _PLACEHOLDER.search(word):
        return ""
    path = _exists(word.removeprefix("./"), here, root)
    if path is None:
        hidden = ignored(here / word) or ignored(root / word)
        return "" if hidden else f"missing script `{word}`"
    if run and path.is_file() and not os.access(path, os.X_OK):
        return f"script `{word}` is not executable"
    return ""


def _command_problems(token: _Token, here: Path, root: Path, ignored: _Ignore) -> Iterator[str]:
    for words in _commands(token.text):
        if words[0] == "just" and len(words) > 1 and _RECIPE_NAME.match(words[1]):
            name = words[1]
            folder = _justfile_dir(here, root)
            # a trailing `-` is a prefix such as `just repos-` or a cut-off glob, not a recipe
            known = name.endswith("-") or name in _EXAMPLES
            if folder is not None and not known and name not in wiring.recipe_names(folder):
                yield f"no recipe `just {name}`"
        for index, word in enumerate(words):
            # Run directly: the head of a code-block line, or of an inline command with arguments.
            run = index == 0 and (token.kind == "fence" or len(words) > 1)
            problem = _script_problem(word, run=run, here=here, root=root, ignored=ignored)
            if problem:
                yield problem


def _findings(path: Path, root: Path, ignored: _Ignore) -> Iterator[tuple[int, str]]:
    here = path.parent
    tokens = list(_tokens(path.read_text(encoding="utf-8", errors="replace")))
    # A name attributed to another repo once is that repo's everywhere in the file.
    foreign = {t.text for t in tokens if t.elsewhere}
    for token in tokens:
        if token.text in foreign:
            continue
        if token.kind == "link":
            problem = _link_problem(token.text, here, root, ignored)
            if problem:
                yield token.line, problem
            continue
        commands = list(_command_problems(token, here, root, ignored))
        for problem in commands:
            yield token.line, problem
        if token.kind == "span" and " " not in token.text and not commands:
            problem = _path_problem(token.text, here, root, ignored)
            if problem:
                yield token.line, problem


def _rules(path: Path) -> dict[str, tuple[int, str]]:
    """Return the values a child file may not set differently: the gate command and the test layers."""
    out: dict[str, tuple[int, str]] = {}
    section, fenced = "", False
    for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
        if FENCE.match(line):
            fenced = not fenced
            continue
        heading = None if fenced else HEADING.match(line)
        if heading:
            section = heading.group(2).strip().lower()
        elif fenced:
            if section == "gate" and line.strip() and not line.lstrip().startswith("#"):
                _ = out.setdefault("gate", (number, line.split(" #")[0].strip()))
        else:
            match = _KEY_LINE.match(line)
            if match:
                _ = out.setdefault(match[1].lower(), (number, match[2].strip("`. ")))
    return out


def _contradictions(files: list[Path], root: Path) -> Iterator[str]:
    agents = {p.parent: p for p in files if p.name == "AGENTS.md"}
    for folder, child in agents.items():
        above = next(
            (agents[f] for f in folder.parents if f in agents and f.is_relative_to(root)),
            None,
        )
        if above is None:
            continue
        parent_rules = _rules(above)
        for key, (number, value) in _rules(child).items():
            if key in parent_rules and parent_rules[key][1] != value:
                yield (
                    f"{child.relative_to(root)}:{number}: {key} `{value}` differs from "
                    f"`{parent_rules[key][1]}` in {above.relative_to(root)}:{parent_rules[key][0]}"
                )


def _exemption(root: Path) -> str:
    """Why dossier.yaml exempts the agents part; empty when it does not."""
    try:
        part = config.load(root).parts.get(NAME)
    except config.ConfigError:
        return ""
    return "" if part is None else part.exempt


def check(root: Path) -> Result:
    """Check that the paths and commands the agent files name exist."""
    files = agent_files(root)
    if not files:
        if reason := _exemption(root):
            return not_applicable(
                NAME, f"no AGENTS.md or CLAUDE.md; dossier.yaml exempts the agents part: {reason}"
            )
        return unknown(NAME, "no AGENTS.md or CLAUDE.md to check")
    ignored = _Ignore(root)
    found = [
        f"{path.relative_to(root)}:{line}: {problem}"
        for path in files
        for line, problem in dict.fromkeys(_findings(path, root, ignored))
    ]
    warnings = list(_contradictions(files, root))
    tail = f"; {len(warnings)} warning(s): " + "; ".join(warnings) if warnings else ""
    if found:
        return fail(NAME, f"{len(found)} finding(s): " + "; ".join(found) + tail)
    return ok(NAME, f"what {len(files)} agent file(s) name exists{tail}")
