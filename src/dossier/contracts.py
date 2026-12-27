"""`contracts`: what a user relies on matches the code.

- `CHANGELOG.md` has a `##` heading for the version the package declares (`pyproject.toml`, `Cargo.toml` or
  `package.json`, at the root or up to two folders down, e.g. `rust/Cargo.toml`); no version source is
  `unknown`. With `profile: internal` the changelog is checked only when `CHANGELOG.md` exists.
  With `version: tag` in `dossier.yaml` the version is instead the highest `vX.Y.Z` (or `X.Y.Z`) git tag
  merged into `HEAD`; no such tag (a shallow checkout without tags) is `unknown`.
- Every `generated:` entry in `dossier.yaml` (`path` plus `cmd`, a list of words, run without a shell in the
  repo root, 60 s timeout) prints exactly the file's content: a reference page or schema that equals a fresh
  render. A command that is not installed is `unknown`. With `block: NAME` only the lines between
  `<!-- dossier:NAME:start -->` and `<!-- dossier:NAME:end -->` are compared, so a page can hold
  one generated part.

It runs only the commands the repo itself declares. It cannot check that the changelog entry describes the
change, or semantic-version breaks (use cargo-semver-checks, oasdiff or api-extractor for those).
"""

import os
import re
import shutil
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path

from dossier import config
from dossier.model import Result, dig, parse_json
from dossier.util import fail, not_applicable, ok, unknown, which

NAME = "contracts"
TIMEOUT_S = 60


SKIP_DIRS = frozenset({"node_modules", "target", "venv", "vendor", "dist", "build", "site-packages"})
MAX_DEPTH = 2
SEMVER_TAG = re.compile(r"v?((?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*))")


def _folder_version(folder: Path) -> tuple[str, str] | None:
    """(version, manifest file name) from the first manifest in `folder` that has one."""
    py = folder / "pyproject.toml"
    if py.is_file():
        version = dig(tomllib.loads(py.read_text(encoding="utf-8")), "project", "version")
        if isinstance(version, str):
            return version, py.name
    cargo = folder / "Cargo.toml"
    if cargo.is_file():
        data = tomllib.loads(cargo.read_text(encoding="utf-8"))
        version = dig(data, "package", "version") or dig(data, "workspace", "package", "version")
        if isinstance(version, str):
            return version, cargo.name
    pkg = folder / "package.json"
    if pkg.is_file():
        version = dig(parse_json(pkg.read_text(encoding="utf-8")), "version")
        if isinstance(version, str):
            return version, pkg.name
    return None


def _subfolders(folder: Path) -> list[Path]:
    return sorted(
        d for d in folder.iterdir() if d.is_dir() and not d.name.startswith(".") and d.name not in SKIP_DIRS
    )


def _tag_version(root: Path) -> tuple[str, str] | None:
    """(version, "git tag NAME") of the highest release tag merged into `HEAD`; None when git has none."""
    git = shutil.which("git")
    if git is None:
        return None
    # a hook runs with GIT_DIR set, which would answer for another repo than `root`
    env = {k: v for k, v in os.environ.items() if k not in {"GIT_DIR", "GIT_WORK_TREE"}}
    try:
        run = subprocess.run(  # noqa: S603 - fixed argv, no shell
            [git, "tag", "--list", "--merged", "HEAD"],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return None
    if run.returncode != 0:
        return None
    found = [(m[1], tag) for tag in run.stdout.split() if (m := SEMVER_TAG.fullmatch(tag))]
    if not found:
        return None
    version, tag = max(found, key=lambda f: tuple(int(n) for n in f[0].split(".")))
    return version, f"git tag {tag}"


def _takes_tag(root: Path) -> bool:
    try:
        return config.load(root).version == config.TAG_VERSION
    except config.ConfigError:
        return False


def declared_version(root: Path) -> tuple[str, str] | None:
    """(version, source): the release tag with `version: tag`, else the first manifest that has one.

    The root manifest wins; else the sub-folders are searched breadth first, `MAX_DEPTH` levels down (for
    example `rust/Cargo.toml` or `app/ui/package.json`), alphabetically within a level. A sub-folder source is
    named by its path relative to the root.
    """
    if _takes_tag(root):
        return _tag_version(root)
    level = [root]
    for depth in range(MAX_DEPTH + 1):
        for folder in level:
            found = _folder_version(folder)
            if found is not None:
                version, name = found
                return version, name if folder == root else (folder / name).relative_to(root).as_posix()
        if depth < MAX_DEPTH:
            level = [sub for folder in level for sub in _subfolders(folder)]
    return None


def _version(root: Path) -> tuple[tuple[str, str] | None, str]:
    """(`declared_version`, else why it is unknown)."""
    try:
        found = declared_version(root)
    except (OSError, ValueError) as error:  # ValueError: bad TOML, JSON or encoding
        return None, f"cannot read a version manifest: {error}"
    if found is not None:
        return found, ""
    if _takes_tag(root):
        return None, "version: tag, but no vX.Y.Z tag is merged into HEAD (fetch the tags)"
    manifests = "no version in pyproject.toml, Cargo.toml or package.json (root or two levels down)"
    return None, f"{manifests}; set `version: tag` in dossier.yaml when the tag is the only source"


def _changelog(root: Path) -> tuple[list[str], list[str]]:
    """(problems, unknowns) for the changelog."""
    log = root / "CHANGELOG.md"
    if not log.is_file() and config.is_internal(root):
        return [], []
    found, why = _version(root)
    if found is None:
        return [], [why]
    version, source = found
    if not log.is_file():
        return [f"CHANGELOG.md not found (version {version} in {source})"], []
    heads = [ln for ln in log.read_text(encoding="utf-8").splitlines() if ln.startswith("## ")]
    if not any(version in h for h in heads):
        return [f"CHANGELOG.md has no '## ' heading for {version} ({source})"], []
    return [], []


@dataclass(frozen=True)
class Render:
    """What a `generated:` command gave: its output, else the problem or the reason it is unknown."""

    output: str | None = None
    problem: str = ""
    unknown: str = ""


def render(root: Path, entry: config.Generated) -> Render:
    """Run the command the repo declares for `entry`: argv, no shell, with a timeout."""
    exe = which(root, entry.cmd[0])
    if exe is None:
        return Render(unknown=f"{entry.path}: command {entry.cmd[0]} not installed")
    try:
        run = subprocess.run(  # noqa: S603 - argv from the repo's own dossier.yaml, no shell
            [exe, *entry.cmd[1:]],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return Render(unknown=f"{entry.path}: {' '.join(entry.cmd)} timed out")
    if run.returncode != 0:
        return Render(problem=f"{entry.path}: {' '.join(entry.cmd)} exited {run.returncode}")
    return Render(output=run.stdout)


def _generated(root: Path, entries: tuple[config.Generated, ...]) -> tuple[list[str], list[str]]:
    problems: list[str] = []
    unknowns: list[str] = []
    for entry in entries:
        made = render(root, entry)
        if made.unknown:
            unknowns.append(made.unknown)
        problem = made.problem if made.output is None else _compare(root, entry, made.output)
        if problem:
            problems.append(problem)
    return problems, unknowns


def span(lines: list[str], name: str) -> tuple[int, int] | None:
    """Line numbers of the two markers of `name`; None unless there is one start, then one end."""
    marker = re.compile(rf"<!-- dossier:{re.escape(name)}:(start|end)\b.*-->")
    found = [(m.group(1), i) for i, ln in enumerate(lines) if (m := marker.fullmatch(ln.strip()))]
    if [kind for kind, _ in found] != ["start", "end"]:
        return None
    return found[0][1], found[1][1]


def _block(text: str, name: str) -> str | None:
    """Return the lines between the markers of `name`; None without a proper pair of markers."""
    lines = text.splitlines()
    found = span(lines, name)
    return None if found is None else "\n".join(lines[found[0] + 1 : found[1]])


def with_block(text: str, name: str, rendered: str) -> str:
    """`text` with the block `name` holding `rendered`; the blank lines around the old content stay.

    `text` comes back unchanged when the block is already current, has no proper pair of markers, or when
    the output is empty or would itself break the markers: a fix never blanks or unbalances a block.
    """
    lines = text.splitlines(keepends=True)
    found = span(lines, name)
    body = rendered.strip("\n")
    old = _block(text, name)
    if found is None or old is None or not body.strip() or old.strip("\n") == body:
        return text
    inner = lines[found[0] + 1 : found[1]]
    filled = [i for i, ln in enumerate(inner) if ln.strip()]
    before = filled[0] if filled else 1
    after = len(inner) - filled[-1] - 1 if filled else 1
    new = "".join([*lines[: found[0] + 1], "\n" * before, f"{body}\n", "\n" * after, *lines[found[1] :]])
    written = _block(new, name)
    return new if written is not None and written.strip("\n") == body else text


def _compare(root: Path, entry: config.Generated, rendered: str) -> str:
    """Why the committed file, or its named block, is not what the command printed; empty when it is."""
    where = f"{entry.path} block {entry.block}" if entry.block else entry.path
    command = " ".join(entry.cmd)
    target = root / entry.path
    if not target.is_file():
        return f"{where}: not found (regenerate with {command})"
    current = target.read_text(encoding="utf-8")
    if not entry.block:
        return "" if current.rstrip() == rendered.rstrip() else f"{where}: differs from {command}"
    block = _block(current, entry.block)
    if block is None:
        return (
            f"{where}: needs one `<!-- dossier:{entry.block}:start -->` line followed by one "
            f"`<!-- dossier:{entry.block}:end -->` line"
        )
    # blank lines around the content are Markdown spacing, not a difference
    return "" if block.strip("\n") == rendered.strip("\n") else f"{where}: differs from {command}"


def check(root: Path) -> Result:
    """Check the changelog names the declared version and generated files equal a fresh render."""
    entries: tuple[config.Generated, ...] = ()
    try:
        entries = config.load(root).generated
    except config.ConfigError as exc:
        if (root / config.FILE_NAME).is_file():
            return fail(NAME, f"{config.FILE_NAME}: {exc}")
    log_problems, log_unknowns = _changelog(root)
    gen_problems, gen_unknowns = _generated(root, entries)
    problems, unknowns = log_problems + gen_problems, log_unknowns + gen_unknowns
    if problems:
        return fail(NAME, "; ".join(problems + unknowns))
    if unknowns:
        return unknown(NAME, "; ".join(unknowns))
    if not entries and not (root / "CHANGELOG.md").is_file():
        return not_applicable(NAME, "no CHANGELOG.md or generated files: optional in the internal profile")
    log_note = "changelog names the version"
    if not (root / "CHANGELOG.md").is_file():
        log_note = "no CHANGELOG.md (optional in the internal profile)"
    return ok(NAME, f"{log_note}; {len(entries)} generated file(s) current")
