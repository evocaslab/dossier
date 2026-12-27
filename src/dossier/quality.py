"""`quality`: `docs/quality.md` states each quality requirement in the keyed-block form.

Opt-in: the page exists, a part of `dossier.yaml` lists it, or the repo's AGENTS.md or CLAUDE.md has a
`Conformance:` line naming `quality-requirements`. A repo that did not opt in passes.

Checks: each `## QA-n: <title>` heading has exactly one fenced `yaml` block whose `id` equals it; ids
unique, a retired id (listed under `## Retired`) never used again; required keys (id, attribute, statement,
check, status, source) with known `attribute`, `status` and `check.kind`; `measure` or a `measure_from` that
resolves, "not measured" only with `status: gap`; `enforced` has a gate, test or conformance check whose
`ref` exists; a `manual` check has a `last:` date at most 180 days old; a `gap` names backlog items that
exist or existed; `source`, `stories` and `decisions` resolve; the index between the `quality-index` markers
equals a fresh render.

It cannot check whether a test means the requirement, whether the number is right, or whether a gate
actually ran.
"""

import re
import subprocess
from pathlib import Path

import yaml

from dossier import testindex
from dossier.model import Finding, Result, Status, as_list, as_map, parse_yaml
from dossier.util import (
    DATE,
    FENCE,
    HEADING,
    fail,
    not_applicable,
    ok,
    parse_date,
    sections,
    today,
    unknown,
    writable,
    yaml_blocks,
)

NAME = "quality"
PAGE = Path("docs/quality.md")
OPT_IN = "quality-requirements"
START = "<!-- quality-index:start"
END = "<!-- quality-index:end -->"
MANUAL_MAX_DAYS = 180
ATTRIBUTES = (
    "Functional suitability",
    "Performance efficiency",
    "Compatibility",
    "Interaction capability",
    "Usability",
    "Reliability",
    "Security",
    "Maintainability",
    "Flexibility",
    "Portability",
    "Safety",
)
STATUSES = ("enforced", "measured", "target", "gap")
KINDS = ("gate", "test", "conformance", "manual", "none")
ENFORCING = ("gate", "test", "conformance")
REQUIRED = ("id", "attribute", "statement", "check", "status", "source")
_ENTRY = re.compile(r"^(QA-[0-9]+):\s*(.+)$")
_ID = re.compile(r"\bQA-[0-9]+\b")
_ITEM = re.compile(r"^B-\d{6}-[a-z0-9-]+$")
_DECISION = re.compile(r"^D-\d{6}-[a-z0-9-]+$")
_REQUEST = re.compile(r"^R-\d{10}-[0-9a-f]+$")
_RECIPE = re.compile(r"^@?([A-Za-z_][\w-]*)(?:\s+[^:=]*)?:(?!=)")
_HOOK = re.compile(r"^\s*-\s+id:\s*['\"]?([\w.-]+)", re.MULTILINE)
_CONFORMANCE = re.compile(r"^\s*(?:[-*]\s*)?Conformance:\s*(.+)$", re.IGNORECASE | re.MULTILINE)


def _read(path: Path) -> str:
    """Text of `path`; empty when it cannot be read."""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return ""


def _conformance(root: Path) -> set[str]:
    ids: set[str] = set()
    for name in ("AGENTS.md", "CLAUDE.md"):
        lines: list[str] = _CONFORMANCE.findall(_read(root / name))
        for line in lines:
            ids.update(part.strip() for part in line.split(",") if part.strip())
    return ids


def _opted_in(root: Path) -> bool:
    if (root / PAGE).is_file() or OPT_IN in _conformance(root):
        return True
    try:
        data = as_map(parse_yaml(_read(root / "dossier.yaml")))
    except yaml.YAMLError:
        return False
    parts = as_map(None if data is None else data.get("parts")) or {}
    for part in parts.values():
        entry = as_map(part)
        if entry is not None and str(PAGE) in (as_list(entry.get("present")) or []):
            return True
    return False


def _finding(rule: str, rid: str, message: str) -> Finding:
    return Finding(rule, f"{PAGE}#{rid}", f"{rid}: {message}")


def _page(rule: str, message: str) -> Finding:
    return Finding(rule, str(PAGE), message)


def _inside(root: Path, name: str) -> Path | None:
    """Find the file `name` of the repo; None when it is missing or outside the repo."""
    path = (root / name).resolve()
    return path if name and path.is_relative_to(root.resolve()) and path.is_file() else None


def _step(node: object, key: str) -> object:
    """One step of a `measure_from` path: a mapping key, or the list entry with that `name`."""
    mapping = as_map(node)
    if mapping is not None:
        return mapping.get(key)
    for item in as_list(node) or []:
        entry = as_map(item)
        if entry is not None and entry.get("name") == key:
            return entry
    return None


def _pointer_ok(root: Path, pointer: str) -> bool:
    name, _, dotted = pointer.strip().partition("#")
    path = _inside(root, name)
    if path is None:
        return False
    if not dotted:
        return True
    try:
        node = parse_yaml(_read(path))
    except yaml.YAMLError:
        return False
    for key in dotted.split("."):
        node = _step(node, key)
    return node is not None


def _recipes(root: Path) -> set[str]:
    files = [root / "justfile", *sorted(root.glob("just/*.just"))]
    return {m.group(1) for f in files for line in _read(f).splitlines() if (m := _RECIPE.match(line))}


def _test_ref_ok(root: Path, ref: str) -> bool:
    """`ref` is a test name, or `<file>: <test name>`."""
    name, sep, test = ref.partition(": ")
    path = _inside(root, name.strip()) if sep else None
    if path is None:
        return ref in testindex.names(root)[0]
    if path.suffix == ".sh":
        return test.strip() in testindex.scan_shell(_read(path))[0]
    live, skipped = testindex.scan_defs(
        _read(path), tests_only=path.suffix == ".rs" and "tests" not in path.parts
    )
    cases, skipped_cases = testindex.scan_cases(_read(path))
    wanted = test.strip()
    return wanted in (live | cases) and wanted not in (skipped | skipped_cases)


def _ref_ok(root: Path, kind: str, ref: str) -> bool:
    if _inside(root, ref) is not None:
        return True
    if kind == "test":
        return _test_ref_ok(root, ref)
    if kind == "conformance":
        return ref in _conformance(root)
    return ref in _HOOK.findall(_read(root / ".pre-commit-config.yaml")) or ref in _recipes(root)


def _existed(root: Path, path: str) -> bool | None:
    """Whether git history ever held `path`; None when git cannot tell."""
    try:
        done = subprocess.run(  # noqa: S603 - fixed argv, no shell
            ["git", "-C", str(root), "log", "-1", "--format=%H", "--", path],  # noqa: S607
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return bool(done.stdout.strip()) if done.returncode == 0 else None


def _gap_problems(root: Path, rid: str, data: dict[object, object]) -> list[Finding]:
    items = as_list(data.get("items")) or []
    if not items:
        return [_finding("gap-items", rid, "status gap needs an `items:` entry")]
    problems: list[Finding] = []
    for item in items:
        path = f"docs/backlog/{item}.md"
        if not isinstance(item, str) or not _ITEM.match(item):
            problems.append(_finding("gap-items", rid, f"item {item!r} is not a B-YYMMDD-slug id"))
        elif _inside(root, path) is None and not _existed(root, path):
            problems.append(_finding("gap-items", rid, f"item {item} is not in docs/backlog/ and never was"))
    return problems


def _source_ok(root: Path, source: str) -> bool:
    """`R-...`, `D-...`, `<file>:<line>` or `<file>#<anchor>`."""
    if _REQUEST.match(source):
        return True
    if _DECISION.match(source):
        return _inside(root, f"docs/decisions/{source}.md") is not None
    name, sep, line = source.rpartition(":")
    if sep and line.isdigit():
        path = _inside(root, name)
        return path is not None and 0 < int(line) <= len(_read(path).splitlines())
    return _inside(root, source.partition("#")[0]) is not None


def _link_problems(root: Path, rid: str, data: dict[object, object]) -> list[Finding]:
    problems: list[Finding] = []
    source = data.get("source")
    if "source" in data and not (isinstance(source, str) and _source_ok(root, source)):
        problems.append(_finding("link", rid, f"source {source!r} does not resolve"))
    page = _read(root / "docs" / "user-stories.md")
    known = {m.group(2).split(":")[0] for line in page.splitlines() if (m := HEADING.match(line))}
    problems.extend(
        _finding("link", rid, f"{key} must be a list, got {data.get(key)!r}")
        for key in ("stories", "decisions")
        if data.get(key) is not None and as_list(data.get(key)) is None
    )
    problems.extend(
        _finding("link", rid, f"story {s!r} is not in docs/user-stories.md")
        for s in as_list(data.get("stories")) or []
        if not (isinstance(s, str) and s in known)
    )
    problems.extend(
        _finding("link", rid, f"decision {d!r} is not in docs/decisions/")
        for d in as_list(data.get("decisions")) or []
        if not (isinstance(d, str) and _inside(root, f"docs/decisions/{d}.md"))
    )
    return problems


def _measure_problems(root: Path, rid: str, data: dict[object, object]) -> list[Finding]:
    measure, pointers = data.get("measure"), data.get("measure_from")
    if not measure and not pointers:
        return [_finding("measure", rid, "no measure and no measure_from")]
    problems: list[Finding] = []
    if isinstance(measure, str) and "not measured" in measure.lower() and data.get("status") != "gap":
        problems.append(_finding("measure", rid, '"not measured" needs status gap'))
    if isinstance(pointers, str):
        problems.extend(
            _finding("measure-from", rid, f"measure_from {p.strip()} does not resolve")
            for p in pointers.split(",")
            if not _pointer_ok(root, p)
        )
    elif pointers is not None:
        problems.append(_finding("measure-from", rid, "measure_from must be a string"))
    return problems


def _check_problems(root: Path, rid: str, data: dict[object, object]) -> list[Finding]:
    check_map = as_map(data.get("check"))
    kind = None if check_map is None else check_map.get("kind")
    status = data.get("status")
    if check_map is None or not isinstance(kind, str) or kind not in KINDS:
        return [_finding("check-kind", rid, f"check.kind {kind!r} not in {', '.join(KINDS)}")]
    problems: list[Finding] = []
    ref = check_map.get("ref")
    if status == "enforced":
        if kind not in ENFORCING:
            problems.append(
                _finding("enforced", rid, f"enforced needs kind {', '.join(ENFORCING)}, got {kind}")
            )
        elif not (isinstance(ref, str) and _ref_ok(root, kind, ref)):
            problems.append(_finding("enforced-ref", rid, f"check.ref {ref!r} does not resolve"))
    if kind == "manual":
        found: list[str] = DATE.findall(str(data.get("last", "")))
        dates = [d for text in found if (d := parse_date(text))]
        if not dates or (today() - max(dates)).days > MANUAL_MAX_DAYS:
            problems.append(
                _finding("manual-age", rid, f"manual check needs `last:` within {MANUAL_MAX_DAYS} days")
            )
    return problems


def _load(body: str) -> dict[object, object] | str:
    """Read the yaml mapping of an entry, or say why there is none."""
    blocks = yaml_blocks(body.splitlines())
    if len(blocks) != 1:
        return f"{len(blocks)} yaml blocks, want 1"
    try:
        data = as_map(parse_yaml(blocks[0]))
    except yaml.YAMLError:
        return "yaml block does not parse"
    return "yaml block is not a mapping" if data is None else data


def _entry_problems(root: Path, rid: str, body: str) -> list[Finding]:
    data = _load(body)
    if isinstance(data, str):
        return [_finding("yaml", rid, data)]
    problems = [_finding("key-missing", rid, f"no {k}") for k in REQUIRED if k not in data]
    if data.get("id") != rid:
        problems.append(_finding("id-mismatch", rid, f"block id {data.get('id')!r} differs from the heading"))
    if data.get("attribute") not in ATTRIBUTES:
        problems.append(
            _finding("attribute", rid, f"attribute {data.get('attribute')!r} is not ISO/IEC 25010")
        )
    if data.get("status") not in STATUSES:
        problems.append(
            _finding("status", rid, f"status {data.get('status')!r} not in {', '.join(STATUSES)}")
        )
    if data.get("status") == "gap":
        problems.extend(_gap_problems(root, rid, data))
    return (
        problems
        + _measure_problems(root, rid, data)
        + _check_problems(root, rid, data)
        + _link_problems(root, rid, data)
    )


def _cell(value: object) -> str:
    return str(value or "").replace("|", "\\|").replace("\n", " ").strip()


def _render(entries: list[tuple[str, str, str]]) -> str:
    """Render the index table of (id, title, body) entries."""
    rows = ["| Id | Attribute | Requirement | Check | Status |", "| --- | --- | --- | --- | --- |"]
    for rid, title, body in entries:
        data = _load(body)
        if isinstance(data, str):
            data = {}
        check_map = as_map(data.get("check")) or {}
        ref = check_map.get("ref")
        how = f"{_cell(check_map.get('kind'))} `{_cell(ref)}`" if ref else _cell(check_map.get("kind"))
        cells = (rid, _cell(data.get("attribute")), _cell(title), how, _cell(data.get("status")))
        rows.append(f"| {' | '.join(cells)} |")
    return "\n".join(rows)


def _entries(text: str) -> list[tuple[str, str, str]]:
    return [(m.group(1), m.group(2), body) for title, body in sections(text, 2) if (m := _ENTRY.match(title))]


def _markers(text: str) -> tuple[int, int] | None:
    """Offsets of the text between the start marker's line and the end marker.

    A marker counts only at the start of its own line, outside fences: a page may mention or show the markers.
    """
    fenced = False
    offset = 0
    start = -1
    for line in text.splitlines(keepends=True):
        if FENCE.match(line):
            fenced = not fenced
        elif not fenced:
            if start < 0 and line.lstrip().startswith(START):
                start = offset
            elif start >= 0 and line.strip() == END:
                closed = text.find("-->", start)
                return (closed + len("-->"), offset + line.index(END)) if closed < offset else None
        offset += len(line)
    return None


def _indexed(text: str, span: tuple[int, int]) -> str:
    return f"{text[: span[0]]}\n\n{_render(_entries(text))}\n\n{text[span[1] :]}"


def fixed(root: Path, text: str) -> str:
    """`text` of the page with a current index, for `check --fix`.

    Unchanged when the repo did not opt in, there are no markers or entries, an entry cannot be read (its
    row would come out blank), or the index differs only in the blank lines around it.
    """
    span = _markers(text)
    entries = _entries(text)
    if not _opted_in(root) or span is None or not entries:
        return text
    if any(isinstance(_load(body), str) for _, _, body in entries):
        return text
    return text if text[span[0] : span[1]].strip() == _render(entries) else _indexed(text, span)


def write(root: Path) -> bool:
    """Rewrite the index between the markers; True when the page changed. ValueError when there is none."""
    page = root / PAGE
    text = _read(page)
    span = _markers(text)
    if span is None:
        msg = f"{PAGE} has no `{START} -->` and `{END}` markers"
        raise ValueError(msg)
    new = _indexed(text, span)
    if new != text:
        writable(root, page)
        _ = page.write_text(new, encoding="utf-8")
    return new != text


def check(root: Path) -> Result:
    """`docs/quality.md` has one valid keyed block per requirement, resolving checks and a current index."""
    if not _opted_in(root):
        return not_applicable(NAME, f"not opted in (no {PAGE})")
    page = root / PAGE
    if not page.is_file():
        return fail(NAME, f"{PAGE} not found, but the repo opted in")
    text = _read(page)
    if not text:
        return unknown(NAME, f"{PAGE} is empty or cannot be read")
    entries = _entries(text)
    if not entries:
        return fail(NAME, f"{PAGE} has no `## QA-n: <title>` entries")
    titles = [title for title, _ in sections(text, 2)]
    problems = [
        _page("heading", f"heading '{t}' is not `QA-n: <title>`")
        for t in titles
        if t.startswith("QA") and not _ENTRY.match(t)
    ]
    ids = [rid for rid, _, _ in entries]
    problems.extend(
        _finding("duplicate", r, "id used twice") for r in sorted({i for i in ids if ids.count(i) > 1})
    )
    retired = {
        m.group(0)
        for title, body in sections(text, 2)
        if title == "Retired"
        for line in body.splitlines()
        if (m := _ID.search(line))
    }
    problems.extend(
        _finding("retired-reused", r, f"{r} is retired but used again") for r in sorted(retired & set(ids))
    )
    for rid, _, body in entries:
        problems.extend(_entry_problems(root, rid, body))
    span = _markers(text)
    if span is None:
        problems.append(
            _page("index", "no quality-index markers; add them and run `dossier quality --write`")
        )
    elif text[span[0] : span[1]].strip() != _render(entries):
        problems.append(_page("index", "index is out of date; run `dossier quality --write`"))
    if problems:
        message = f"{len(problems)} problem(s): " + "; ".join(p.message for p in problems)
        return Result(NAME, Status.FAIL, message, tuple(problems))
    return ok(NAME, f"{len(entries)} requirement(s) valid, index current")
