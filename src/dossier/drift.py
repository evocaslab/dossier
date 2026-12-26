"""`drift`: hand-written pages whose `rests_on:` globs saw later git commits.

A page may declare the paths it depends on in YAML front matter (`rests_on: [...]`) or with a comment line
(`<!-- rests_on: path/a, src/**/*.py -->`). Each declared page is checked against git history for commits
after the page's last commit that touched a matching path.

By default drift is a warning (`ok` with a warning message). Set `drift: {max_commits: N}` in `dossier.yaml`
to fail (exit 1) when any page exceeds `N` commits behind. Missing `git` or a non-git directory returns
`unknown`. The matcher helpers (`parse_rests_on`, `matches_glob`, `commits_after`) are designed to be reused
by `decisions.py stale`.
"""

import re
import shutil
import subprocess
from dataclasses import dataclass
from itertools import takewhile
from pathlib import Path

from dossier import config
from dossier.model import Finding, Result, Status, as_list
from dossier.util import front_matter, not_applicable, ok, rel, strip_fences, unknown

NAME = "drift"
TIMEOUT_S = 30
_COMMENT_RESTS_ON = re.compile(r"<!--\s*rests_on\s*:\s*(.*?)\s*-->", re.IGNORECASE)


class GitError(Exception):
    """Git is missing, timed out or returned a non-zero exit status."""


@dataclass(frozen=True)
class PageDrift:
    """Drift result for one committed page carrying `rests_on:` globs."""

    path: str
    globs: tuple[str, ...]
    page_commit: str
    count: int
    newest_sha: str = ""
    newest_subject: str = ""


def _normalize_path(value: str) -> str:
    text = value.strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text.lstrip("/")


def _glob_to_regex(pattern: str) -> re.Pattern[str]:
    norm = _normalize_path(pattern)
    if norm.endswith("/"):
        norm += "**"
    parts: list[str] = ["^"]
    i = 0
    length = len(norm)
    while i < length:
        if norm.startswith("**/", i):
            parts.append("(?:.*/)?")
            i += 3
        elif norm.startswith("**", i):
            parts.append(".*")
            i += 2
        elif norm[i] == "*":
            parts.append("[^/]*")
            i += 1
        elif norm[i] == "?":
            parts.append("[^/]")
            i += 1
        else:
            parts.append(re.escape(norm[i]))
            i += 1
    parts.append("$")
    return re.compile("".join(parts), re.DOTALL)  # a file name may hold a line break


def matches_glob(path: str, pattern: str) -> bool:
    """Return True when POSIX `path` matches `pattern` (supports `*`, `?`, `**`, trailing `/`)."""
    return _glob_to_regex(pattern).match(_normalize_path(path)) is not None


def _dedupe(items: list[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in items:
        item = raw.strip()
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return tuple(out)


def parse_rests_on(text: str) -> tuple[str, ...]:
    """Extract `rests_on:` globs from YAML front matter and `<!-- rests_on: ... -->` comments."""
    found: list[str] = []
    meta, _ = front_matter(text)
    if meta is not None and "rests_on" in meta:
        value = meta["rests_on"]
        if isinstance(value, str):
            found.append(value)
        elif (items := as_list(value)) is not None:
            found.extend(item for item in items if isinstance(item, str))
    for line in strip_fences(text):
        for match in _COMMENT_RESTS_ON.finditer(line):
            found.extend(str(match[1]).split(","))
    return _dedupe(found)


def _pages(root: Path) -> list[Path]:
    files = [root / name for name in ("README.md", "WHY.md", "ARCHITECTURE.md") if (root / name).is_file()]
    docs = root / "docs"
    if docs.is_dir():
        files.extend(sorted(docs.rglob("*.md")))
    return files


def _git_bin() -> str:
    exe = shutil.which("git")
    if exe is None:
        msg = "git not installed"
        raise GitError(msg)
    return exe


def _git(root: Path, git_exe: str, *args: str, no_match: bool = False) -> str:
    """Run git and return its output; with `no_match`, a silent exit 1 is an empty answer."""
    try:
        run = subprocess.run(  # noqa: S603 - fixed git argv, no shell, timeout
            [git_exe, *args],
            cwd=root,
            capture_output=True,
            # A path or a commit subject may hold any bytes.
            encoding="utf-8",
            errors="surrogateescape",
            timeout=TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        msg = f"git {args[0]} timed out after {TIMEOUT_S} s"
        raise GitError(msg) from exc
    if no_match and run.returncode == 1 and not run.stderr.strip():
        return ""
    if run.returncode != 0:
        detail = (run.stderr or run.stdout).strip().splitlines()
        msg = _printable(detail[0]) if detail else f"git {args[0]} exited {run.returncode}"
        raise GitError(msg)
    return run.stdout


def _printable(text: str) -> str:
    """Return git output with each byte that is not UTF-8 as U+FFFD, so that it can be printed."""
    return text.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


def _watched(glob: str) -> str:
    """Return the longest path without a wildcard that holds all `glob` can match ("" is everything)."""
    norm = _normalize_path(glob)
    wild = re.search(r"[*?]", norm)
    if wild is None:
        return norm.rstrip("/")
    return norm[: wild.start()].rpartition("/")[0]


@dataclass(frozen=True)
class _Commit:
    """One commit: its hashes, its subject and the paths it touched below the checked folder."""

    full: str
    sha: str
    subject: str
    paths: tuple[str, ...]


def _read_commits(root: Path, git_exe: str, prefix: str, bases: list[str], globs: set[str]) -> list[_Commit]:
    """Return the commits, newest first, that are missing from at least one of `bases` and may match `globs`.

    One read serves every page. The pathspecs only narrow it: `_glob_to_regex` decides what matches.
    """
    # A revision that every base holds: nothing behind it is new to any page. Unrelated histories have none.
    common = _git(root, git_exe, "merge-base", "--octopus", *bases, no_match=True).strip()
    revisions = f"{common}..HEAD" if common else "HEAD"
    watched = {_watched(glob) for glob in globs}
    specs = [] if "" in watched else [f":(top,literal){prefix}{path}" for path in sorted(watched)]
    output = _git(
        root,
        git_exe,
        # NUL is the one character that neither a path nor a subject can hold; -z also leaves paths unquoted.
        *("log", "-z", revisions, "--format=%x00%H%x00%h%x00%s", "--name-only"),
        # Every branch is walked, a merge itself is no change, and a moved file touches both of its paths.
        *("--full-history", "--no-merges", "--no-renames", "--", *specs),
    )
    return _parse_commits(output, prefix)


def _parse_commits(output: str, prefix: str) -> list[_Commit]:
    """Parse the NUL-separated log: an empty field, full hash, short hash, subject, then the paths.

    The hashes and the subject are taken by position, as a subject may be empty. A path never is, so the next
    empty field ends the paths.
    """
    commits: list[_Commit] = []
    fields = iter(output.split("\0")[1:])
    while full := next(fields, ""):
        sha, subject = next(fields), next(fields)
        names = list(takewhile(bool, fields))
        if names:
            names[0] = names[0].removeprefix("\n")  # git puts one before the first path
        paths = tuple(name[len(prefix) :] for name in names if name.startswith(prefix))
        commits.append(_Commit(full, sha, _printable(subject), paths))
    return commits


def _drift_of(
    root: Path, git_exe: str, prefix: str, declared: list[tuple[Path, tuple[str, ...]]]
) -> list[PageDrift]:
    """Return the drift of each committed page of `declared`, in its order."""
    pages: list[tuple[str, tuple[str, ...], str]] = []
    for page, globs in declared:
        page_rel = _normalize_path(rel(root, page))
        if base := _git(root, git_exe, "log", "-1", "--format=%H", "--", page_rel).strip():
            pages.append((page_rel, globs, base))
    if not pages:
        return []
    bases = list(dict.fromkeys(base for _, _, base in pages))
    commits = _read_commits(root, git_exe, prefix, bases, {glob for _, globs, _ in pages for glob in globs})
    after = {base: set(_git(root, git_exe, "rev-list", f"{base}..HEAD").split()) for base in bases}
    found: list[PageDrift] = []
    for page_rel, globs, base in pages:
        regexes = [_glob_to_regex(glob) for glob in globs]
        hits = [
            commit
            for commit in commits
            if commit.full in after[base] and any(rx.match(path) for path in commit.paths for rx in regexes)
        ]
        found.append(
            PageDrift(
                path=page_rel,
                globs=globs,
                page_commit=base,
                count=len(hits),
                newest_sha=hits[0].sha if hits else "",
                newest_subject=hits[0].subject if hits else "",
            )
        )
    return found


def commits_after(
    root: Path,
    page: Path,
    globs: tuple[str, ...],
    *,
    git_exe: str | None = None,
    prefix: str | None = None,
) -> PageDrift | None:
    """Count commits after `page`'s last commit that touched any path matching `globs`.

    Returns None when `page` has no commit yet. Raises `GitError` when git is missing or fails.
    """
    exe = git_exe or _git_bin()
    show_prefix = _git(root, exe, "rev-parse", "--show-prefix").strip() if prefix is None else prefix
    return next(iter(_drift_of(root, exe, show_prefix, [(page, globs)])), None)


def _format_drift(item: PageDrift) -> str:
    label = f"{item.newest_sha} {item.newest_subject}".strip()
    return f"{item.path}: {item.count} commit(s) (newest {label})"


def _report(checked: list[PageDrift], threshold: int | None) -> Result:
    drifted = [item for item in checked if item.count > 0]
    if threshold is not None:
        over = [item for item in drifted if item.count > threshold]
        if over:
            findings = tuple(Finding(rule="drift", part=d.path, message=_format_drift(d)) for d in over)
            detail = "; ".join(_format_drift(d) for d in over)
            return Result(
                NAME,
                Status.FAIL,
                f"{len(over)} page(s) drifted past max_commits {threshold}: {detail}",
                findings,
            )
    if drifted:
        detail = "; ".join(_format_drift(d) for d in drifted)
        return ok(NAME, f"{len(checked)} page(s) checked; warning: {len(drifted)} drifted: {detail}")
    return ok(NAME, f"{len(checked)} page(s) checked; no drift")


def check(root: Path) -> Result:
    """Report pages whose `rests_on:` globs saw commits after the page's last commit."""
    threshold: int | None = None
    try:
        loaded = config.load(root)
        threshold = loaded.drift.max_commits if loaded.drift else None
    except config.ConfigError as exc:
        if (root / config.FILE_NAME).is_file():
            return Result(NAME, Status.FAIL, f"{config.FILE_NAME}: {exc}")
    declared: list[tuple[Path, tuple[str, ...]]] = []
    for page in _pages(root):
        globs = parse_rests_on(page.read_text(encoding="utf-8"))
        if globs:
            declared.append((page, globs))
    if not declared:
        return not_applicable(NAME, "no pages declare rests_on:")
    try:
        exe = _git_bin()
        prefix = _git(root, exe, "rev-parse", "--show-prefix").strip()
        checked = _drift_of(root, exe, prefix, declared)
    except GitError as exc:
        return unknown(NAME, str(exc))
    if not checked:
        return not_applicable(NAME, f"{len(declared)} page(s) declare rests_on:, none is committed yet")
    return _report(checked, threshold)
