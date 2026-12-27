"""`check --fix` and `--diff`: the safe fixes.

A fix is safe when it only rewrites text that is derived from another source, so nothing the repo states by
hand changes: a marked `generated:` block (`contracts`), the masthead block behind `uses` badges
(`claims`), the `readme:` blocks (`readme-current`), the index of `docs/quality.md` (`quality`) and a
`README.registry.md` copy (`registry`). The
rewrite is the one `--write` of those commands, or the declared command's own output.

Never fixed: a whole `generated:` file (a schema that differs is a contract change to look at), anything
that states a decision or a record (exempt reasons, statuses, dates, `uses` names, thresholds), a skipped or
unselected check, a file with CR line ends, a file outside the repo.

The fixes are planned in memory, in that order, so a later one reads what an earlier one would write and a
second run plans nothing.
"""

import contextlib
import difflib
import os
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from dossier import config, contracts, masthead, quality, readme, registry


@dataclass(frozen=True)
class Change:
    """One file before and after its safe fixes; `old` is None for a file that does not exist yet."""

    path: Path
    name: str
    old: str | None
    new: str
    checks: tuple[str, ...]


@dataclass
class _Plan:
    """The changes so far, read back by the fixers that come later."""

    root: Path
    changes: dict[Path, Change] = field(default_factory=dict[Path, Change])

    def read(self, path: Path) -> str | None:
        """Return the text of `path` as planned; None when it is missing, unreadable or must not be fixed."""
        real = path.resolve()
        if not real.is_relative_to(self.root):
            return None
        if real in self.changes:
            return self.changes[real].new
        try:
            data = real.read_bytes()
            return None if b"\r" in data else data.decode("utf-8")
        except (OSError, UnicodeError):
            return None

    def put(self, path: Path, check: str, new: str) -> None:
        """Plan `new` for `path`; nothing when that is what it holds, or the file must not be fixed."""
        real = path.resolve()
        current = self.read(real)
        if current == new or (current is None and real.exists()) or not real.is_relative_to(self.root):
            return
        before = self.changes.get(real)
        old = current if before is None else before.old
        checks = (check,) if before is None else tuple(dict.fromkeys((*before.checks, check)))
        self.changes[real] = Change(real, real.relative_to(self.root).as_posix(), old, new, checks)


def _contracts(plan: _Plan) -> None:
    try:
        entries = config.load(plan.root).generated
    except config.ConfigError:
        return
    for entry in entries:
        if not entry.block:
            continue
        made = contracts.render(plan.root, entry)
        current = plan.read(plan.root / entry.path)
        if made.output is not None and current is not None:
            new = contracts.with_block(current, entry.block, made.output)
            plan.put(plan.root / entry.path, contracts.NAME, new)


def _claims(plan: _Plan) -> None:
    readme = plan.root / masthead.README
    current = plan.read(readme)
    try:
        cfg = config.load(plan.root).masthead
        if cfg is None or not cfg.uses or current is None:
            return
        # A badge nothing earns raises here: it is never written.
        plan.put(readme, "claims", masthead.expected(plan.root, current)[1])
    except (config.ConfigError, masthead.MastheadError):
        return


def _readme(plan: _Plan) -> None:
    path = plan.root / readme.README
    current = plan.read(path)
    if current is None:
        return
    try:
        plan.put(path, readme.NAME, readme.wanted(plan.root, current))
    except readme.ReadmeError:
        return


def _quality(plan: _Plan) -> None:
    page = plan.root / quality.PAGE
    current = plan.read(page)
    if current is not None:
        plan.put(page, quality.NAME, quality.fixed(plan.root, current))


def _registry(plan: _Plan) -> None:
    texts = {path: change.new for path, change in plan.changes.items()}
    fresh, _ = registry.copies(plan.root, registry.packages(plan.root), texts)
    for copy, text in fresh.items():
        plan.put(copy, registry.NAME, text)


# In this order: the registry copy is made from a README that the earlier ones may change.
FIXERS: dict[str, Callable[[_Plan], None]] = {
    contracts.NAME: _contracts,
    "claims": _claims,
    readme.NAME: _readme,
    quality.NAME: _quality,
    registry.NAME: _registry,
}


def plan(root: Path, selected: Iterable[str]) -> list[Change]:
    """Plan the safe fixes of the `selected` checks; writes nothing."""
    wanted = set(selected)
    found = _Plan(root.resolve())
    for name, fixer in FIXERS.items():
        if name in wanted:
            # An unreadable file gets no fix; `checks.run` then reports the check `unknown` and names it.
            with contextlib.suppress(OSError, UnicodeDecodeError):
                fixer(found)
    return sorted(found.changes.values(), key=lambda c: c.name)


def write(change: Change) -> None:
    """Replace the file in one step: a synced new file beside it, renamed over it; the mode stays."""
    exists = change.path.exists()
    if exists and not os.access(change.path, os.W_OK):
        msg = f"{change.name} is read-only"
        raise PermissionError(msg)
    mode = change.path.stat().st_mode & 0o7777 if exists else 0o644
    handle, name = tempfile.mkstemp(dir=change.path.parent, prefix=f".{change.path.name}.")
    temporary = Path(name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
            _ = stream.write(change.new)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.chmod(mode)
        _ = temporary.replace(change.path)
    finally:
        temporary.unlink(missing_ok=True)


def patch(change: Change) -> str:
    """Render the change as a unified diff that `git apply` takes."""
    before = "/dev/null" if change.old is None else f"a/{change.name}"
    lines = difflib.unified_diff(
        (change.old or "").splitlines(keepends=True),
        change.new.splitlines(keepends=True),
        before,
        f"b/{change.name}",
    )
    return "".join(ln if ln.endswith("\n") else f"{ln}\n\\ No newline at end of file\n" for ln in lines)
