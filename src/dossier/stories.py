"""`stories`: `docs/user-stories.md` follows the keyed-block form.

Checks: each `## <ID>: <goal>` heading has exactly one fenced `yaml` block whose `id` equals it; ids unique
and `^[A-Z]{2,4}-[0-9]+$`; a retired id (listed under `## Retired`) is never used again; required keys (id,
actor, goal, status, accept with at least one line); `status` in built, partial, planned, gap; each `gwt`
starts with Given and has when and then; in a `built` entry every line names a `test` that exists in a tracked
test file (a Rust fn marked `#[test]`, `#[tokio::test]` or `#[sqlx::test]` counts anywhere in `*.rs`,
inline modules in `src/` included; a skipped or ignored test does not); `proof.screen` names an existing file;
the Index table lists exactly the entries.

It cannot check whether a test passes or means the line, whether the actor is real, or whether `proof.cmd`
works.
"""

import re
from pathlib import Path

import yaml

from dossier.model import Finding, Result, Status, as_list, as_map, parse_yaml
from dossier.util import FENCE, HEADING, fail, ok, unknown

NAME = "stories"
PAGE = Path("docs/user-stories.md")
ID = re.compile(r"^[A-Z]{2,4}-[0-9]+$")
ENTRY = re.compile(r"^([A-Z]{2,4}-[0-9]+):\s*(.+)$")
STATUSES = ("built", "partial", "planned", "gap")
REQUIRED = ("id", "actor", "goal", "status", "accept")
_TEST_FILE = re.compile(r"(^test_.*\.py$|_test\.(py|go|rs)$|\.(test|spec)\.[cm]?[jt]sx?$)")
_TEST_DIRS = ("tests", "test", "__tests__", "spec")
_SKIP_DIRS = {".git", ".venv", "node_modules", "target", "dist", "build", ".worktrees"}


def _blocks(lines: list[str]) -> list[str]:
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


def _split(text: str) -> tuple[dict[str, list[str]], list[str], list[str], list[str]]:
    """Entries by id (their lines), the Index lines, the Retired lines, and malformed `##` headings."""
    entries: dict[str, list[str]] = {}
    index: list[str] = []
    retired: list[str] = []
    bad: list[str] = []
    target: list[str] | None = None
    fenced = False
    dupes: list[str] = []
    for line in text.splitlines():
        if FENCE.match(line):
            fenced = not fenced
        m = None if fenced else HEADING.match(line)
        if m and len(m.group(1)) == 2:  # noqa: PLR2004 - level-2 headings
            title = m.group(2)
            e = ENTRY.match(title)
            if title == "Index":
                target = index
            elif title == "Retired":
                target = retired
            elif e:
                if e.group(1) in entries:
                    dupes.append(e.group(1))
                target = entries.setdefault(e.group(1), [])
            else:
                bad.append(title)
                target = None
            continue
        if m and len(m.group(1)) == 1:
            target = None
            continue
        if target is not None:
            target.append(line)
    bad.extend(f"{d} (duplicate)" for d in dupes)
    return entries, index, retired, bad


_DEF = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:def|fn)\s+(\w+)")
_RUST_TEST_ATTR = re.compile(r"#\[\s*(?:\w+::)*test\b")
_SKIP_ATTR = re.compile(r"#\[\s*ignore\b|@pytest\.mark\.skip")
_JS_CASE = re.compile(r"\b(?:it|test)(\.\w+)?\s*\(\s*(['\"`])(.+?)\2")
_JS_SKIP = {".skip", ".todo"}
_SHELL_DEF = re.compile(r"^[ \t]*(?:function[ \t]+([\w-]+)|([\w-]+)[ \t]*\(\))", re.MULTILINE)


def _scan_defs(text: str, *, tests_only: bool) -> tuple[set[str], set[str]]:
    """Names of fns/defs and whether each is skipped; `tests_only` keeps just fns marked as Rust tests."""
    live: set[str] = set()
    skipped: set[str] = set()
    attrs: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(("#[", "@")):
            attrs.append(stripped)
            continue
        m = _DEF.match(line)
        if m:
            marked = any(_RUST_TEST_ATTR.match(a) for a in attrs)
            if marked or not tests_only:
                (skipped if any(_SKIP_ATTR.match(a) for a in attrs) else live).add(m.group(1))
        if stripped and not stripped.startswith(("//", "#")):
            attrs = []
    return live, skipped


def _scan_cases(text: str) -> tuple[set[str], set[str]]:
    """Names given to `it(...)`, `test(...)`; `.skip` and `.todo` ones are skipped."""
    live: set[str] = set()
    skipped: set[str] = set()
    for m in _JS_CASE.finditer(text):
        (skipped if m.group(1) in _JS_SKIP else live).add(m.group(3))
    return live, skipped


def _scan_shell(text: str) -> tuple[set[str], set[str]]:
    """Names of shell functions; shell has no skip marker, so none is skipped."""
    return {m.group(1) or m.group(2) for m in _SHELL_DEF.finditer(text)}, set()


def _test_index(root: Path) -> tuple[set[str], set[str]]:
    """Names of tests that run, and of tests that exist but are skipped or ignored.

    In a test file (a test directory or a test file name) every fn counts; in any other `*.rs` file, such as
    an inline `#[cfg(test)]` module in `src/`, only a fn marked `#[test]`, `#[tokio::test]` or
    `#[sqlx::test]` does.
    """
    live: set[str] = set()
    skipped: set[str] = set()
    for path in root.rglob("*"):
        if not path.is_file() or _SKIP_DIRS & set(path.relative_to(root).parts):
            continue
        in_test_dir = any(part in _TEST_DIRS for part in path.relative_to(root).parts[:-1])
        is_test_file = bool(_TEST_FILE.search(path.name)) or (
            in_test_dir and path.suffix in {".py", ".rs", ".ts", ".js", ".sh"}
        )
        if not is_test_file and path.suffix != ".rs":
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if path.suffix == ".sh":
            found = [_scan_shell(text)]
        else:
            found = [_scan_defs(text, tests_only=not is_test_file)]
            if is_test_file:
                found.append(_scan_cases(text))
        for lv, sk in found:
            live |= lv
            skipped |= sk
    return live, skipped - live


def _gwt_ok(text: str) -> bool:
    low = text.lower()
    return text.startswith("Given ") and " when " in low and " then " in low


def _story(rule: str, sid: str, message: str) -> Finding:
    """Build a finding about one story: the part is `docs/user-stories.md#<id>`."""
    return Finding(rule, f"{PAGE}#{sid}", f"{sid}: {message}")


def _page(rule: str, message: str) -> Finding:
    """Build a finding about the page as a whole."""
    return Finding(rule, str(PAGE), message)


def _test_problem(sid: str, test: object, index: tuple[set[str], set[str]] | None, i: int) -> list[Finding]:
    """Check the `test` of accept line `i` in a built entry."""
    if not isinstance(test, str) or not test:
        return [_story("test-unnamed", sid, f"built, but accept line {i} names no test")]
    if index is None:
        return []
    if test in index[1]:
        return [_story("test-skipped", sid, f"test {test} is skipped or ignored")]
    if test not in index[0]:
        return [_story("test-not-found", sid, f"test {test} not found in the test files")]
    return []


def _check_accept(
    sid: str, data: dict[object, object], root: Path, index: tuple[set[str], set[str]] | None
) -> list[Finding]:
    problems: list[Finding] = []
    accept = as_list(data.get("accept"))
    if not accept:
        return [_story("accept-empty", sid, "accept needs at least one line")]
    for i, item in enumerate(accept, start=1):
        line = as_map(item)
        gwt = None if line is None else line.get("gwt")
        if line is None or not isinstance(gwt, str):
            problems.append(_story("gwt-missing", sid, f"accept line {i} has no gwt"))
            continue
        if not _gwt_ok(gwt):
            problems.append(_story("gwt-form", sid, f"accept line {i} is not Given / when / then"))
        if data.get("status") == "built":
            problems.extend(_test_problem(sid, line.get("test"), index, i))
    proof = as_map(data.get("proof"))
    screen = None if proof is None else proof.get("screen")
    if isinstance(screen, str) and "/" in screen and not (root / screen.split("#")[0]).exists():
        problems.append(_story("proof-screen", sid, f"proof.screen {screen} not found"))
    return problems


def _check_entry(
    sid: str, lines: list[str], root: Path, index: tuple[set[str], set[str]] | None
) -> list[Finding]:
    blocks = _blocks(lines)
    if len(blocks) != 1:
        return [_story("yaml-blocks", sid, f"{len(blocks)} yaml blocks, want 1")]
    try:
        data = as_map(parse_yaml(blocks[0]))
    except yaml.YAMLError:
        return [_story("yaml-parse", sid, "yaml block does not parse")]
    if data is None:
        return [_story("yaml-mapping", sid, "yaml block is not a mapping")]
    problems = [_story("key-missing", sid, f"no {k}") for k in REQUIRED if k not in data]
    if data.get("id") != sid:
        problems.append(_story("id-mismatch", sid, f"block id {data.get('id')!r} differs from the heading"))
    if data.get("status") not in STATUSES:
        problems.append(_story("status", sid, f"status {data.get('status')!r} not in {', '.join(STATUSES)}"))
    return problems + _check_accept(sid, data, root, index)


def _index_ids(lines: list[str]) -> set[str]:
    ids: set[str] = set()
    for line in lines:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.lstrip().startswith("|") and cells and ID.match(cells[0]):
            ids.add(cells[0])
    return ids


def check(root: Path) -> Result:
    """`docs/user-stories.md` has one valid keyed block per entry, an exact Index, and no reused id."""
    page = root / PAGE
    if not page.is_file():
        return unknown(NAME, f"{PAGE} not found")
    entries, index, retired, bad = _split(page.read_text(encoding="utf-8"))
    if not entries:
        return fail(NAME, f"{PAGE} has no `## US-n: <goal>` entries")
    problems = [_page("heading", f"heading '{t}' is not `<ID>: <goal>`, Index or Retired") for t in bad]
    built = any("status: built" in "\n".join(lines) for lines in entries.values())
    tests = _test_index(root) if built else None
    for sid, lines in entries.items():
        problems.extend(_check_entry(sid, lines, root, tests))
    listed = _index_ids(index)
    if listed != set(entries):
        missing, extra = sorted(set(entries) - listed), sorted(listed - set(entries))
        problems.append(_page("index", f"Index differs from the entries (missing {missing}, extra {extra})"))
    # The first id on a Retired line is the retired one; later ids are the reason ("merged into US-1").
    retired_ids = {m.group(0) for line in retired if (m := re.search(r"[A-Z]{2,4}-[0-9]+", line))}
    reused = sorted(set(entries) & retired_ids)
    problems.extend(_story("retired-reused", r, f"{r} is retired but used again") for r in reused)
    if problems:
        message = f"{len(problems)} problem(s): " + "; ".join(p.message for p in problems)
        return Result(NAME, Status.FAIL, message, tuple(problems))
    return ok(NAME, f"{len(entries)} stor(y/ies) valid, Index matches")
