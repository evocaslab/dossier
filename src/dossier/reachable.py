"""`reachable`: every file listed under `parts` is at most two links away from README.md."""

from pathlib import Path
from urllib.parse import unquote

from dossier import config
from dossier.model import Result
from dossier.util import fail, link_targets, not_applicable, strip_fences, unknown
from dossier.util import ok as ok_

NAME = "reachable"
MAX_HOPS = 2
PAGE_SUFFIXES = (".md", ".html", ".htm")
EXEMPT_PREFIXES = ("AGENTS.md", "LICENSE")


def _targets(root: Path, page: Path) -> set[Path]:
    """Paths inside `root` that `page` links to (fragments and queries dropped, URLs skipped)."""
    found: set[Path] = set()
    try:
        text = page.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return found
    root_resolved = root.resolve()
    for line in strip_fences(text):
        for target in link_targets(line):
            path_part = unquote(target.split("#", 1)[0].split("?", 1)[0])
            if (
                not path_part
                or "://" in path_part
                or path_part.startswith("//")
                or ":" in path_part.split("/")[0]
            ):
                continue
            dest = (
                root / path_part.lstrip("/") if path_part.startswith("/") else page.parent / path_part
            ).resolve()
            if dest.is_relative_to(root_resolved) and dest.exists():
                found.add(dest)
    return found


def _reached(root: Path) -> set[Path]:
    """Return the resolved paths README.md reaches in at most `MAX_HOPS` links (README itself included)."""
    start = (root / "README.md").resolve()
    seen = {start}
    frontier = {start}
    for _ in range(MAX_HOPS):
        step: set[Path] = set()
        for page in frontier:
            if page.is_file() and page.suffix.lower() in PAGE_SUFFIXES:
                step |= _targets(root, page)
        frontier = step - seen
        seen |= step
    return seen


def _is_reached(root: Path, rel: str, reached: set[Path]) -> bool:
    path = (root / rel).resolve()
    if path in reached:
        return True
    # A folder part counts when the folder or one of its files is linked.
    return path.is_dir() and any(r == path or r.is_relative_to(path) for r in reached)


def check(root: Path) -> Result:
    """Fail naming each `parts` path that README.md does not reach in at most two links."""
    if not (root / "README.md").is_file():
        return unknown(NAME, "no README.md to start from")
    try:
        doc = config.load(root)
    except config.ConfigError as exc:
        return unknown(NAME, str(exc))
    reached = _reached(root)
    paths = sorted({rel for part in doc.parts.values() for rel in part.present})
    checked = [
        p for p in paths if not Path(p.rstrip("/")).name.startswith(EXEMPT_PREFIXES) and p != "README.md"
    ]
    missing = [p for p in checked if not _is_reached(root, p, reached)]
    if missing:
        return fail(
            NAME,
            f"{len(missing)} part file(s) not reached from README.md in {MAX_HOPS} links: "
            + ", ".join(missing),
        )
    if not checked:
        return not_applicable(NAME, "dossier.yaml lists no part file that README.md has to reach")
    return ok_(NAME, f"{len(checked)} part file(s) reached from README.md in at most {MAX_HOPS} links")
