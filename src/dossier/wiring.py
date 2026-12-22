"""Which ecosystem checkers a repo really runs: read from its hooks, workflows and the recipes they call.

A masthead `uses` badge needs this evidence. It reads the pre-commit hooks (not the manual-only ones), the
`run` and `uses` steps of workflows that push, pull requests or a schedule start, and the just recipes those
call. A command whose failure is swallowed (`|| true`, `--warn`, `continue-on-error`) is not a check. Nothing
is run, and a script file that a recipe calls is not followed.
"""

import re
import shlex
from collections.abc import Iterator
from pathlib import Path

import yaml

from dossier.model import as_list, as_map, parse_yaml

# The tools a badge can name, each with the subcommands that are a check.
TOOLS: dict[str, frozenset[str]] = {
    "brandforge": frozenset({"check"}),
    "dossier": frozenset({"check", "masthead", "registry"}),
    "needs": frozenset({"check", "lint"}),
    "ommascore": frozenset({"verdict"}),
    "public-ready": frozenset({"check"}),
    "svgward": frozenset({"check"}),
    "tierline": frozenset({"check"}),
}
OWNER = "evocaslab"
_CONFIGS = (".pre-commit-config.yaml", ".pre-commit-config.yml")
JUSTFILES = ("justfile", "Justfile", ".justfile")
_CI_EVENTS = frozenset({"push", "pull_request", "merge_group", "schedule"})
_SEPARATORS = ("&&", "||", "|", ";")
_ENV = re.compile(r"^[A-Za-z_]\w*=")
_VALUE_FLAGS = frozenset(
    {
        "--from",
        "--spec",
        "--with",
        "--python",
        "-p",
        "--exclude-newer",
        "--project",
        "--directory",
        "--group",
        "--extra",
    }
)
# Flags that make a subcommand write instead of check.
_WRITES = frozenset({"--write", "--update"})
_PARAM = r"""\s+[*+$]?\w[\w-]*(?:=(?:"[^"]*"|'[^']*'|[^\s:"']+))?"""
_RECIPE = re.compile(rf"^@?(?P<name>[A-Za-z_][\w-]*)(?:{_PARAM})*\s*:(?!=)(?P<deps>[^#]*)")
_FALSE = re.compile(r"^\$\{\{\s*false\s*\}\}$|^false$", re.IGNORECASE)


def _yaml(path: Path) -> dict[object, object]:
    try:
        data = parse_yaml(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError):
        return {}
    return as_map(data) or {}


def _dicts(value: object) -> list[dict[object, object]]:
    items = as_list(value)
    if items is None:
        return []
    return [m for m in map(as_map, items) if m is not None]


def _events(on: object) -> set[str]:
    """Return the event names of a workflow's `on:` value (a string, a list or a mapping)."""
    if isinstance(on, str):
        return {on}
    items = as_list(on)
    if items is not None:
        return {str(e) for e in items}
    mapping = as_map(on)
    if mapping is not None:
        return {str(e) for e in mapping}
    return set()


def _lines(script: str) -> Iterator[str]:
    """Logical lines: backslash continuations joined, comment lines dropped."""
    for line in script.replace("\\\n", " ").splitlines():
        text = line.strip()
        if text and not text.startswith("#"):
            yield text


def _words(segment: str) -> list[str]:
    try:
        return shlex.split(segment, comments=True)
    except ValueError:
        return []


def _command(words: list[str]) -> list[str]:
    """Strip env assignments and runners (`uv run`, `uvx`, `pipx run`, `cargo run`) from a line."""
    i = 0
    while i < len(words) and (_ENV.match(words[i]) or words[i] == "env"):
        i += 1
    rest = words[i:]
    if rest[:2] == ["cargo", "run"] and "--" in rest:
        cut = rest.index("--")
        package = next((rest[n + 1] for n in range(2, cut - 1) if rest[n] in {"-p", "--package"}), "")
        return [package.removeprefix(f"{OWNER}-"), *rest[cut + 1 :]]
    if rest[:2] in (["uv", "run"], ["pipx", "run"]):
        j = 2
    elif rest[:1] == ["uvx"]:
        j = 1
    else:
        return rest
    while j < len(rest) and rest[j].startswith("-"):
        j += 2 if rest[j] in _VALUE_FLAGS else 1
    return rest[j:]


def _segments(line: str) -> list[tuple[str, str]]:
    """Split a line on `&&`, `||`, `|` and `;` outside quotes: (segment, separator); `#` ends it."""
    out: list[tuple[str, str]] = []
    quote = ""
    start = i = 0
    while i < len(line):
        char = line[i]
        if quote:
            if char == "\\" and quote == '"':
                i += 1
            elif char == quote:
                quote = ""
        elif char in "'\"":
            quote = char
        elif char == "\\":
            i += 1
        elif char == "#" and (i == 0 or line[i - 1].isspace()):
            break
        else:
            sep = next((s for s in _SEPARATORS if line.startswith(s, i)), "")
            if sep:
                out.append((line[start:i], sep))
                i += len(sep)
                start = i
                continue
        i += 1
    out.append((line[start : min(i, len(line))], ""))
    return out


def _swallows(words: list[str]) -> bool:
    """Tell whether `words` (after `||`) make the failure of the command before it harmless."""
    return bool(words) and (words[0] in {"true", ":", "echo", "printf"} or words[:2] == ["exit", "0"])


def _commands(line: str) -> Iterator[list[str]]:
    line = line.lstrip("@")
    if line.startswith("-"):  # just: a leading `-` ignores the exit status
        return
    segments = _segments(line)
    for n, (segment, sep) in enumerate(segments):
        words = _words(segment)
        if "--warn" in words:
            continue
        if sep == "||" and n + 1 < len(segments) and _swallows(_words(segments[n + 1][0])):
            continue
        command = _command(words)
        if command:
            yield command


def _recipes(root: Path) -> dict[str, list[str]]:
    """Recipe name to its lines; a dependency becomes a `just <name>` line."""
    out: dict[str, list[str]] = {}
    for path in _imported(root):
        current: list[str] | None = None
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line[:1] in {" ", "\t"}:
                if current is not None:
                    if current and current[-1].endswith("\\"):
                        current[-1] = f"{current[-1][:-1]} {line.strip()}"
                    else:
                        current.append(line.strip())
                continue
            match = _RECIPE.match(line)
            if match:
                deps: list[str] = re.findall(r"[A-Za-z_][\w-]*", match["deps"])
                current = out.setdefault(match["name"], [f"just {d}" for d in deps])
            elif line.strip():
                current = None
    return out


_IMPORT = re.compile(r"""^(?:import|mod)\??\s+(?:[\w-]+\s+)?['"](?P<path>[^'"]+)['"]""")
_HEAD = re.compile(r"^@?(?P<name>[A-Za-z_][\w-]*)(?:\s+[^:]*)?:(?!=)")
_ALIAS = re.compile(r"^alias\s+(?P<name>[\w-]+)\s*:=")
_MOD = re.compile(r"^mod\??\s+(?P<name>[\w-]+)")


def _imported(root: Path) -> list[Path]:
    """List the justfile and the files it reaches through `import` and `mod`, not every `just/*.just`."""
    pending = [root / name for name in JUSTFILES]
    seen: list[Path] = []
    while pending:
        path = pending.pop(0)
        if path in seen or not path.is_file():
            continue
        seen.append(path)
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if match := _IMPORT.match(line):
                pending.append(path.parent / match["path"])
            elif match := _MOD.match(line):
                name = match["name"]
                pending.extend(
                    path.parent / candidate
                    for candidate in (f"{name}.just", f"{name}/mod.just", f"{name}/justfile")
                )
    return seen


def recipe_names(folder: Path) -> frozenset[str]:
    """Names `just` accepts in `folder`: recipes, aliases and modules of its justfile and what it imports."""
    pending = [folder / name for name in JUSTFILES]
    if (folder / "just").is_dir():
        pending.extend((folder / "just").glob("*.just"))
    seen: set[Path] = set()
    names: set[str] = set()
    while pending:
        path = pending.pop()
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if match := _IMPORT.match(line):
                pending.append(path.parent / match["path"])
            if match := _ALIAS.match(line) or _MOD.match(line) or _HEAD.match(line):
                names.add(match["name"])
    return frozenset(names)


def _hooks(root: Path) -> Iterator[tuple[str, str]]:
    """(`tool`, name) for a published ecosystem hook, or (`run`, line) for a local one."""
    for name in _CONFIGS:
        config = _yaml(root / name)
        for repo in _dicts(config.get("repos")):
            url = str(repo.get("repo", "")).removesuffix("/").removesuffix(".git")
            for hook in _dicts(repo.get("hooks")):
                stages = hook.get("stages") or config.get("default_stages")
                args = [str(a) for a in as_list(hook.get("args")) or []]
                if stages == ["manual"] or "--warn" in args:
                    continue
                if "entry" in hook:
                    yield "run", shlex.join([*_words(str(hook["entry"])), *args])
                    continue
                tool = url.rsplit("/", 1)[-1]
                if url.endswith(f"github.com/{OWNER}/{tool}") and hook.get("id") == tool:
                    yield "tool", tool


def _disabled(condition: object) -> bool:
    """Tell whether an `if:` is always false: the YAML boolean, `false` or `${{ false }}`."""
    return condition is False or (isinstance(condition, str) and bool(_FALSE.match(condition.strip())))


def _steps(root: Path) -> Iterator[tuple[str, str]]:
    """Yield the same pairs for the steps of the workflows that run on their own."""
    folder = root / ".github" / "workflows"
    if not folder.is_dir():
        return
    for path in sorted([*folder.glob("*.yml"), *folder.glob("*.yaml")]):
        data = _yaml(path)
        on = data.get("on", data.get(True))  # YAML 1.1 reads a bare `on` key as true
        if not _events(on) & _CI_EVENTS:
            continue
        jobs = as_map(data.get("jobs"))
        for job in _dicts(list(jobs.values()) if jobs is not None else []):
            if job.get("continue-on-error") or _disabled(job.get("if")):
                continue
            for step in _dicts(job.get("steps")):
                if step.get("continue-on-error") or _disabled(step.get("if")):
                    continue
                uses = str(step.get("uses", "")).partition("@")[0]
                options = as_map(step.get("with"))
                updates = options is not None and options.get("mode") == "masthead-update"
                if uses.startswith(f"{OWNER}/") and not updates:
                    yield "tool", uses.removeprefix(f"{OWNER}/")
                for line in _lines(str(step.get("run", ""))):
                    yield "run", line


def wired(root: Path) -> frozenset[str]:
    """Return the tools of `TOOLS` that a hook or a workflow of the repo really runs as a check."""
    found: set[str] = set()
    pending = [*_hooks(root), *_steps(root)]
    recipes = _recipes(root)
    seen: set[str] = set()
    while pending:
        kind, value = pending.pop()
        if kind == "tool":
            found.add(value)
            continue
        for command in _commands(value):
            head = command[0].rsplit("/", 1)[-1]
            if head == "just":
                for name in command[1:]:
                    if name in recipes and name not in seen:
                        seen.add(name)
                        pending.extend(("run", line) for line in recipes[name])
            elif (
                head in TOOLS
                and len(command) > 1
                and command[1] in TOOLS[head]
                and not _WRITES & set(command)
            ):
                found.add(head)
    return frozenset(found & TOOLS.keys())
