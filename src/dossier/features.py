"""`features`: `docs/features.yaml` says what the product does, and never claims more than the stories prove.

The file is `schema: 1` and a `features:` list; each entry has `id` (`f.<kebab-slug>`), `name`, `summary` and
`status` (built, partial, planned), and may have `public` (true or false) and `usecases`. Checks: ids are
well formed and unique; texts are non-empty strings; a story id in `usecases` exists in
`docs/user-stories.md`; a `built` feature names only `built` stories. Other keys are the repo's own and are
not read; a use case that is not a story id (`uc.*`, an architecture element) is not looked up.

It cannot check whether the feature works or the summary is true.
"""

from dataclasses import dataclass
from pathlib import Path

import yaml

from dossier import stories
from dossier.model import Result, as_list, as_map, parse_yaml
from dossier.util import fail, not_applicable, ok, unknown

NAME = "features"
FILE = Path("docs/features.yaml")
SCHEMA = 1


class FeaturesError(Exception):
    """`docs/features.yaml` or the stories cannot be read; the message says why."""


@dataclass(frozen=True)
class Feature:
    """One entry, with the problems found in it."""

    name: str
    summary: str
    status: str
    public: bool
    problems: tuple[str, ...] = ()


def _story_statuses(root: Path) -> dict[str, str] | None:
    try:
        return stories.statuses(root)
    except (OSError, UnicodeError) as exc:
        msg = f"cannot read {stories.PAGE}: {exc}"
        raise FeaturesError(msg) from exc


def _story_problems(fid: str, status: str, usecases: object, known: dict[str, str] | None) -> list[str]:
    out: list[str] = []
    for uc in as_list(usecases) or []:
        sid = str(uc)
        if not stories.ID.match(sid):
            continue
        if known is None or sid not in known:
            out.append(f"{fid}: story {sid} is not in {stories.PAGE}")
        elif status == "built" and known[sid] != "built":
            out.append(f"{fid}: built, but story {sid} is {known[sid] or 'without a status'}")
    return out


def _entry(number: int, raw: object, seen: set[str], known: dict[str, str] | None) -> Feature:
    data = as_map(raw)
    if data is None:
        return Feature("", "", "", public=False, problems=(f"entry {number} is not a mapping",))
    fid = str(data.get("id", ""))
    label = fid or f"entry {number}"
    problems: list[str] = []
    if not fid.startswith("f.") or not fid[2:].replace("-", "").isalnum() or fid != fid.lower():
        problems.append(f"{label}: id must look like f.<kebab-slug>")
    elif fid in seen:
        problems.append(f"{label}: duplicate id")
    seen.add(fid)
    texts: dict[str, str] = {}
    for key in ("name", "summary"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            texts[key] = " ".join(value.split())
        else:
            problems.append(f"{label}: `{key}` must be a non-empty string")
    status = str(data.get("status", ""))
    if status not in stories.STATUSES[:3]:
        problems.append(f"{label}: `status` must be one of {', '.join(stories.STATUSES[:3])}")
    public = data.get("public", False)
    if not isinstance(public, bool):
        problems.append(f"{label}: `public` must be true or false")
    problems.extend(_story_problems(label, status, data.get("usecases"), known))
    return Feature(texts.get("name", ""), texts.get("summary", ""), status, public is True, tuple(problems))


def load(root: Path) -> list[Feature]:
    """Read every entry of `docs/features.yaml`; FeaturesError when the file cannot be read as a list."""
    try:
        data = as_map(parse_yaml((root / FILE).read_text(encoding="utf-8")))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        msg = f"cannot read {FILE}: {exc}"
        raise FeaturesError(msg) from exc
    entries = None if data is None else as_list(data.get("features"))
    if data is None or data.get("schema") != SCHEMA or entries is None:
        msg = f"{FILE} needs `schema: {SCHEMA}` and a `features` list"
        raise FeaturesError(msg)
    known = _story_statuses(root)
    seen: set[str] = set()
    return [_entry(i, raw, seen, known) for i, raw in enumerate(entries, start=1)]


def published(found: list[Feature]) -> list[Feature]:
    """Return what a public page may show: `public: true`, built, and nothing wrong with the entry."""
    return [f for f in found if f.public and f.status == "built" and not f.problems]


def check(root: Path) -> Result:
    """`docs/features.yaml` is well formed and no built feature names an unbuilt or missing story."""
    if not (root / FILE).is_file():
        return not_applicable(NAME, f"no {FILE}")
    try:
        found = load(root)
    except FeaturesError as exc:
        return unknown(NAME, str(exc))
    problems = [p for f in found for p in f.problems]
    if problems:
        return fail(NAME, f"{len(problems)} problem(s): " + "; ".join(problems))
    return ok(NAME, f"{len(found)} feature(s) valid, {len(published(found))} public")
