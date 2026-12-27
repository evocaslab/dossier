"""The checks. Each takes the repo root and returns one `Result`. No network, no LLM."""

import re
import subprocess
from collections.abc import Callable
from html import unescape
from pathlib import Path
from urllib.parse import unquote

from dossier import (
    agents,
    boundaries,
    config,
    contracts,
    decisions,
    drift,
    features,
    freshness,
    frontdoor,
    masthead,
    placeholders,
    quality,
    reachable,
    readme,
    registry,
    stories,
)
from dossier.model import Result, Status
from dossier.util import HEADING as _HEADING
from dossier.util import fail as _fail
from dossier.util import link_targets as _targets
from dossier.util import ok as _ok
from dossier.util import strip_fences as _strip_fences

README_MAX_LINES = 150
_MIN_SECTIONS = 3
_LONG_SECTION_LINES = 40
ROOT_PAGES = ("CONTRIBUTING.md", "SECURITY.md", "CHANGELOG.md", "WHY.md")
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
# A code span (kept whole), or an underscore emphasis pair; an underscore inside a word is neither.
_EMPHASIS = re.compile(
    r"""(?P<code> `[^`]*` )
    | (?<!\w) (?P<mark> _{1,3} ) (?=[^\s_]) (?P<text> .+? ) (?<=[^\s_]) (?P=mark) (?!\w)""",
    re.VERBOSE,
)


# The parts of an opening HTML tag, over several lines too. The possessive `*+` and `++` never backtrack.
_TAG_START = re.compile(r"<([A-Za-z][A-Za-z0-9-]*+)")
_TAG_ATTRIBUTE = re.compile(
    r"""\s++ (?P<name>[^\s"'<>/=]++)
    (?: \s*+ = \s*+ (?: "(?P<double>[^"]*+)" | '(?P<single>[^']*+)' | (?P<bare>[^\s"'=<>`]++) ) )?+""",
    re.VERBOSE,
)
_TAG_END = re.compile(r"\s*+/?>")
_MAX_TAG = 10_000  # characters read for one tag, so that many open tags cannot make the check slow


def _slug(heading: str) -> str:
    """GitHub-style anchor for a heading."""
    text = _EMPHASIS.sub(lambda m: m["code"] or m["text"], heading.lower())
    text = re.sub(r"[^\w\- ]", "", text)
    return text.strip().replace(" ", "-")


def _anchors(path: Path) -> set[str]:
    seen: dict[str, int] = {}
    anchors: set[str] = set()
    text = path.read_text(encoding="utf-8")
    for line in _strip_fences(text):
        m = _HEADING.match(line)
        if m:
            base = _slug(m.group(2))
            n = seen.get(base, 0)
            seen[base] = n + 1
            anchors.add(base if n == 0 else f"{base}-{n}")
    return anchors | _html_anchors(placeholders.html_source(text))


def _html_anchors(source: str) -> set[str]:
    """Anchors written as HTML: any opening tag's `id`, and the older `<a name="x">`."""
    found: set[str] = set()
    at = 0
    while tag := _TAG_START.search(source, at):
        at = tag.end()
        limit = tag.start() + _MAX_TAG
        names = {"id", "name"} if tag[1].lower() == "a" else {"id"}
        values: set[str] = set()
        end = at
        while item := _TAG_ATTRIBUTE.match(source, end, limit):
            end = item.end()
            if item["name"].lower() in names:
                values.add(unescape(item["double"] or item["single"] or item["bare"] or "").lower())
        if _TAG_END.match(source, end, limit):  # else it is no tag, and its text may hold one
            at = end
            found |= values
    return found - {""}


def _size_warning(readme: Path) -> str:
    """Return a hint (never a failure) when the README is long or one section dwarfs the rest."""
    lines = readme.read_text(encoding="utf-8").splitlines()
    if len(lines) > README_MAX_LINES:
        return f"README.md has {len(lines)} lines (over {README_MAX_LINES}): move detail to docs/ pages"
    sizes: list[int] = []
    for line in _strip_fences("\n".join(lines)):
        if line.startswith("## "):
            sizes.append(0)
        elif sizes:
            sizes[-1] += 1
    if (
        len(sizes) >= _MIN_SECTIONS
        and max(sizes) >= _LONG_SECTION_LINES
        and max(sizes) > sum(sizes) - max(sizes)
    ):
        return f"one README.md section has {max(sizes)} lines, more than all the others together: split it"
    return ""


def _markdown_files(root: Path) -> list[Path]:
    names = ("README.md", "ARCHITECTURE.md", *ROOT_PAGES)
    files = [p for p in (root / n for n in names) if p.is_file()]
    docs = root / "docs"
    if docs.is_dir():
        files.extend(_not_ignored(root, sorted(docs.rglob("*.md"))))
    return files


def _not_ignored(root: Path, paths: list[Path]) -> list[Path]:
    """Drop the paths git ignores (a vendored `node_modules`); keep all of them outside a git repo."""
    if not paths:
        return paths
    try:
        done = subprocess.run(  # noqa: S603
            ["git", "-C", str(root), "check-ignore", "--stdin", "-z"],  # noqa: S607
            input="\0".join(str(p) for p in paths) + "\0",
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return paths
    if done.returncode not in (0, 1):
        return paths
    ignored = {s for s in done.stdout.split("\0") if s}
    return [p for p in paths if str(p) not in ignored]


def _repo_top(root: Path) -> Path:
    """Return the git checkout that holds `root` (a package of a larger repo), else `root` itself."""
    here = root.resolve()
    return next((folder for folder in (here, *here.parents) if (folder / ".git").exists()), here)


def _check_target(root: Path, source: Path, target: str, known: dict[Path, set[str]]) -> str:
    """Empty string when the link resolves, else the reason. `known` keeps the anchors already read."""
    path_part, _, fragment = target.partition("#")
    path_part = unquote(path_part.partition("?")[0])
    if path_part.startswith("/"):  # the repo's root, as GitHub reads it
        dest = root / path_part.lstrip("/")
    else:
        dest = source if not path_part else (source.parent / path_part)
    if not dest.exists():
        return "file not found"
    if not dest.resolve().is_relative_to(_repo_top(root)):
        return "outside the repo"
    if fragment and dest.suffix == ".md" and dest.is_file():
        page = dest.resolve()
        if page not in known:
            known[page] = _anchors(page)
        if fragment.lower() not in known[page]:
            return "heading not found"
    return ""


def links(root: Path) -> Result:
    """Relative links (and `#fragments`) in README, ARCHITECTURE and docs/ resolve."""
    name = "links"
    files = _markdown_files(root)
    if not files:
        return Result(name, Status.UNKNOWN, "no README.md, ARCHITECTURE.md or docs/*.md to check")
    broken: list[str] = []
    known: dict[Path, set[str]] = {}
    count = 0
    for md in files:
        lines = placeholders.without_code(md.read_text(encoding="utf-8"))
        for number, line in enumerate(lines, start=1):
            for target in _targets(line):
                if _SCHEME.match(target) or target.startswith("//"):
                    continue
                count += 1
                problem = _check_target(root, md, target, known)
                if problem:
                    broken.append(f"{md.relative_to(root)}:{number}: {target} ({problem})")
    if broken:
        return _fail(name, f"{len(broken)} broken: " + "; ".join(broken))
    message = f"{count} relative link(s) in {len(files)} file(s) resolve"
    readme = root / "README.md"
    warning = _size_warning(readme) if readme.is_file() else ""
    return _ok(name, f"{message}; warning: {warning}" if warning else message)


def _internal_problems(doc: config.Dossier) -> list[str]:
    """In the internal profile `purpose` and `agents` cannot be exempt, and `agents` names AGENTS.md."""
    out = [
        f"part '{name}' cannot be exempt in the internal profile"
        for name in config.INTERNAL_REQUIRED
        if name in doc.parts and doc.parts[name].exempt
    ]
    agent_files = doc.parts.get("agents")
    if agent_files and agent_files.present and "AGENTS.md" not in agent_files.present:
        out.append("part 'agents' must list AGENTS.md in the internal profile")
    return out


def dossier(root: Path) -> Result:
    """`dossier.yaml` lists every part its kind requires, with existing paths or a reason."""
    name = "dossier"
    try:
        doc = config.load(root)
    except config.ConfigError as exc:
        return _fail(name, str(exc))
    problems: list[str] = [
        f"required part '{req}' is not listed" for req in doc.required if req not in doc.parts
    ]
    if doc.internal:
        problems.extend(_internal_problems(doc))
    for part in doc.parts.values():
        problems.extend(
            f"part '{part.name}': {rel} not found" for rel in part.present if not (root / rel).exists()
        )
    if problems:
        return _fail(name, "; ".join(problems))
    exempt = sum(1 for p in doc.parts.values() if p.exempt)
    profile = ", internal profile" if doc.internal else ""
    return _ok(name, f"kind {doc.kind}{profile}: {len(doc.parts) - exempt} part(s) present, {exempt} exempt")


CHECKS: dict[str, Callable[[Path], Result]] = {
    "front-door": frontdoor.check,
    "links": links,
    "dossier": dossier,
    "reachable": reachable.check,
    "decisions": decisions.check,
    "stories": stories.check,
    "features": features.check,
    "placeholders": placeholders.check,
    "quality": quality.check,
    "freshness": freshness.check,
    "drift": drift.check,
    "contracts": contracts.check,
    "boundaries": boundaries.check,
    "registry": registry.check,
    "claims": masthead.claims,
    "readme-current": readme.check,
    "agents": agents.check,
}


def run(name: str, root: Path) -> Result:
    """Run one check; a file it cannot read makes it `unknown`, never a traceback that stops the others."""
    try:
        return CHECKS[name](root)
    except UnicodeDecodeError as exc:
        return Result(name, Status.UNKNOWN, f"{_holding(root, exc.object)} is not UTF-8 (byte {exc.start})")
    except OSError as exc:
        return Result(name, Status.UNKNOWN, f"could not read: {exc}")


def _holding(root: Path, data: bytes) -> str:
    """Name the file under `root` that holds exactly `data`: a decode error does not say which one."""
    for path in sorted(root.rglob("*")):
        try:
            if path.is_file() and path.stat().st_size == len(data) and path.read_bytes() == data:
                return path.relative_to(root).as_posix()
        except OSError:
            continue
    return "an input"
