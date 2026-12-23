"""Names of the tests a repo has, read from its test files (and Rust inline test modules)."""

import re
from pathlib import Path

_TEST_FILE = re.compile(r"(^test_.*\.py$|_test\.(py|go|rs)$|\.(test|spec)\.[cm]?[jt]sx?$)")
_TEST_DIRS = ("tests", "test", "__tests__", "spec")
_SKIP_DIRS = {".git", ".venv", "node_modules", "target", "dist", "build", ".worktrees"}


_DEF = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:def|fn)\s+(\w+)")
_RUST_TEST_ATTR = re.compile(r"#\[\s*(?:\w+::)*test\b")
_SKIP_ATTR = re.compile(r"#\[\s*ignore\b|@pytest\.mark\.skip")
_JS_CASE = re.compile(r"\b(?:it|test)(\.\w+)?\s*\(\s*(['\"`])(.+?)\2")
_JS_SKIP = {".skip", ".todo"}
_SHELL_DEF = re.compile(r"^[ \t]*(?:function[ \t]+([\w-]+)|([\w-]+)[ \t]*\(\))", re.MULTILINE)


def scan_defs(text: str, *, tests_only: bool) -> tuple[set[str], set[str]]:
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


def scan_cases(text: str) -> tuple[set[str], set[str]]:
    """Names given to `it(...)`, `test(...)`; `.skip` and `.todo` ones are skipped."""
    live: set[str] = set()
    skipped: set[str] = set()
    for m in _JS_CASE.finditer(text):
        (skipped if m.group(1) in _JS_SKIP else live).add(m.group(3))
    return live, skipped


def scan_shell(text: str) -> tuple[set[str], set[str]]:
    """Names of shell functions; shell has no skip marker, so none is skipped."""
    return {m.group(1) or m.group(2) for m in _SHELL_DEF.finditer(text)}, set()


def names(root: Path) -> tuple[set[str], set[str]]:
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
            found = [scan_shell(text)]
        else:
            found = [scan_defs(text, tests_only=not is_test_file)]
            if is_test_file:
                found.append(scan_cases(text))
        for lv, sk in found:
            live |= lv
            skipped |= sk
    return live, skipped - live
