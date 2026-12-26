"""The `front-door` check: what the README must answer for a reader who sees the repo first.

Every repo needs a title and an opening sentence. A repo with a `dossier.yaml` also needs an
install and a usage section with a code block, a maturity line, and links to the pages of its
declared parts (none for an exempt one). With `profile: internal` one run section replaces the
install and usage pair, SECURITY.md and CONTRIBUTING.md are not asked, and a listed `recovery`
part must be linked.
"""

import re
from pathlib import Path
from urllib.parse import unquote

from dossier import config
from dossier.model import Result
from dossier.util import fail, link_targets, ok, sections, strip_fences

NAME = "front-door"
FIRST_SCREEN_LINES = 40
_MIN_PROSE_WORDS = 5

_INSTALL = re.compile(r"^(install(ation|ing| and use)?|setup|getting started|quick ?start)\b", re.IGNORECASE)
_USAGE = re.compile(
    r"^(quick ?start|usage|use(?! with)|examples?|getting started|how to use|install and use)\b",
    re.IGNORECASE,
)
# The internal profile asks for one copy-paste block that runs the thing; installing alone is not running.
_RUN = re.compile(
    r"^(quick ?start|run(ning)?\b|usage|use(?! with)|getting started|how to (use|run)|install and use)",
    re.IGNORECASE,
)
_STATES = (
    "stable|beta|alpha|experimental|active|maintained|unmaintained|wip|in use|in development|concept|"
    "suspended|inactive|abandoned|unsupported|archived"
)
_MATURITY = re.compile(
    rf"^\W*(status|maturity|stability)\b.*\b({_STATES})\b|repostatus\.org/badges/", re.IGNORECASE
)
_CODE_FENCE = re.compile(r"^\s*(```|~~~)", re.MULTILINE)

# part -> the page its link must name. SECURITY and CONTRIBUTING may live in the owner's `.github` repository.
_PAGES: tuple[tuple[str, str], ...] = (
    ("reasoning", "WHY.md"),
    ("design", "ARCHITECTURE.md"),
    ("trust", "SECURITY.md"),
    ("help", "CONTRIBUTING.md"),
)
# Pages the internal profile never asks for.
_PUBLIC_ONLY = ("trust", "help")
# Parts whose declared paths also count: decision records answer "why", another design page "how is it built".
_OWN_PATHS = ("reasoning", "design")


def _basics(text: str) -> str:
    """Empty string when the first screen has a title and a real sentence, else the reason."""
    lines = strip_fences(text)[:FIRST_SCREEN_LINES]
    if not any(line.startswith("# ") for line in lines):
        return f"no `# ` title in the first {FIRST_SCREEN_LINES} lines of README.md"
    prose = [ln for ln in lines if ln.strip() and not ln.lstrip().startswith(("#", "|", "[", "!", "<", ">"))]
    if not any(len(ln.split()) >= _MIN_PROSE_WORDS for ln in prose):
        return "the first screen of README.md has no sentence saying what the repo is"
    return ""


def _has_section(text: str, title: re.Pattern[str]) -> bool:
    """Whether a level 2 or 3 heading matching `title` has a fenced code block in its section."""
    return any(
        title.match(heading.strip()) and _CODE_FENCE.search(body)
        for level in (2, 3)
        for heading, body in sections(text, level)
    )


def _path(target: str) -> str:
    """Strip the fragment, query, leading `./` and trailing slash off a link target."""
    return target.partition("#")[0].partition("?")[0].rstrip("/").removeprefix("./")


def _links_to(target: str, page: str) -> bool:
    """Whether one README link target names `page` (a file or a folder)."""
    path = _path(target).lower()
    wanted = page.rstrip("/").removeprefix("./").lower()
    if page == "SECURITY.md" and path.endswith("/security/policy"):
        return True
    return path == wanted or path.endswith(f"/{wanted}")


def _missing_links(root: Path, text: str, doc: config.Dossier) -> list[str]:
    targets = [t for line in strip_fences(text) for t in link_targets(line)]
    problems: list[str] = []
    for part_name, page in _PAGES:
        part = doc.parts.get(part_name)
        if part is None or part.exempt or (doc.internal and part_name in _PUBLIC_ONLY):
            continue
        pages = [page, *(p for p in part.present if part_name in _OWN_PATHS and p != "README.md")]
        found = [t for t in targets if any(_links_to(t, p) for p in pages)]
        if not found:
            problems.append(f"no link to {page} (part '{part_name}')")
        elif not _has_target(root, found):
            problems.append(f"the link to {page} has no target in the repo")
    if doc.internal:
        problems.extend(_missing_recovery(root, targets, doc))
    return problems


def _has_target(root: Path, found: list[str]) -> bool:
    return any("://" in t or (root / unquote(_path(t)).lstrip("/")).exists() for t in found)


def _missing_recovery(root: Path, targets: list[str], doc: config.Dossier) -> list[str]:
    """Require a link to one of a listed `recovery` part's own paths (it has no fixed page name)."""
    part = doc.parts.get(config.RECOVERY)
    if part is None or part.exempt:
        return []
    pages = [p for p in part.present if p != "README.md"]
    found = [t for t in targets if any(_links_to(t, p) for p in pages)]
    if not found:
        return [f"no link to a recovery page (part '{config.RECOVERY}': runbook, backup)"]
    if not _has_target(root, found):
        return ["the link to the recovery page has no target in the repo"]
    return []


def _missing_sections(text: str, doc: config.Dossier) -> list[str]:
    if doc.internal:
        if _has_section(text, _RUN):
            return []
        return ["no run section with a code block (`## Quick start`, `## Run` or `## Usage`)"]
    problems: list[str] = []
    if not _has_section(text, _INSTALL):
        problems.append("no install section with a code block (`## Install` or `## Quick start`)")
    if not _has_section(text, _USAGE):
        problems.append("no usage section with a code block (`## Quick start` or `## Usage`)")
    return problems


def check(root: Path) -> Result:
    """README.md exists, says what the repo is and, with a dossier, leads to everything else."""
    readme = root / "README.md"
    if not readme.is_file():
        return fail(NAME, "README.md not found")
    text = readme.read_text(encoding="utf-8")
    if problem := _basics(text):
        return fail(NAME, problem)
    try:
        doc = config.load(root)
    except config.ConfigError:
        # The `dossier` check reports a missing or broken file.
        return ok(NAME, "README.md has a title and an opening sentence")
    problems = _missing_sections(text, doc)
    if not any(_MATURITY.search(line) for line in strip_fences(text)):
        problems.append("no maturity line (`Status: stable`, `beta`, `experimental`, ...)")
    problems.extend(_missing_links(root, text, doc))
    if problems:
        return fail(NAME, "README.md: " + "; ".join(problems))
    if doc.internal:
        return ok(NAME, "README.md says what it is, how to run it, its maturity and where to read on")
    return ok(NAME, "README.md says what it is, how to install and use it, its maturity and where to read on")
