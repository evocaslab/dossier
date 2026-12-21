"""Reader for `dossier.yaml` (schema 1)."""

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from dossier.wiring import TOOLS

SCHEMA = 1
KINDS = ("cli", "library", "web", "service")
PARTS = ("identity", "purpose", "reasoning", "design", "contract", "trust", "help", "agents")
# Parts a kind must list (present, or exempt with a reason). Every kind needs all eight today;
# the table is per kind so a later release can relax one without changing the reader.
REQUIRED: dict[str, tuple[str, ...]] = dict.fromkeys(KINDS, PARTS)
FILE_NAME = "dossier.yaml"


class ConfigError(Exception):
    """`dossier.yaml` is missing or malformed; the message says what to fix."""


@dataclass(frozen=True)
class Part:
    """One declared part: paths that exist, or an exemption with its reason."""

    name: str
    present: tuple[str, ...] = ()
    exempt: str = ""


@dataclass(frozen=True)
class Generated:
    """A file, or a marked `block` of it, rendered from the code: `cmd` (argv, no shell) prints it."""

    path: str
    cmd: tuple[str, ...]
    block: str = ""


@dataclass(frozen=True)
class Link:
    """One entry of the masthead links row."""

    text: str
    url: str


@dataclass(frozen=True)
class Masthead:
    """The optional `masthead:` section: what the README top block shows."""

    logo: str
    logo_dark: str = ""
    logo_animated: str = ""
    logo_animated_dark: str = ""
    alt: str = ""
    height: int = 64
    tagline: str = ""
    repo: str = ""
    registry: str = ""
    badges: tuple[str, ...] = ()
    uses: tuple[str, ...] = ()
    links: tuple[Link, ...] = ()
    needs: bool = False


@dataclass(frozen=True)
class Drift:
    """The optional `drift:` section: commit threshold for `dossier check drift`."""

    max_commits: int | None = None


@dataclass(frozen=True)
class Dossier:
    """The parsed file."""

    kind: str
    parts: dict[str, Part] = field(default_factory=dict)
    generated: tuple[Generated, ...] = ()
    boundaries: tuple[str, ...] = ()
    masthead: Masthead | None = None
    drift: Drift | None = None


def _argv(raw: object, where: str) -> tuple[str, ...]:
    if not isinstance(raw, list) or not raw or not all(isinstance(w, str) and w for w in raw):
        msg = f"{where}: `cmd` must be a non-empty list of words (no shell)"
        raise ConfigError(msg)
    return tuple(raw)


def _parse_generated(raw: object) -> tuple[Generated, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        msg = "`generated` must be a list of {path, cmd}"
        raise ConfigError(msg)
    out: list[Generated] = []
    for i, item in enumerate(raw, start=1):
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            msg = f"generated entry {i} needs `path` and `cmd`"
            raise ConfigError(msg)
        block = item.get("block", "")
        if "block" in item and not (isinstance(block, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]*", block)):
            msg = f"generated entry {i}: `block` must be a name of lower-case letters, digits and `-`"
            raise ConfigError(msg)
        out.append(Generated(item["path"], _argv(item.get("cmd"), f"generated entry {i}"), block))
    return tuple(out)


def _parse_drift(raw: object) -> Drift | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        msg = "`drift` must be a mapping with `max_commits`"
        raise ConfigError(msg)
    max_commits = raw.get("max_commits")
    if max_commits is None:
        return Drift()
    if not isinstance(max_commits, int) or isinstance(max_commits, bool) or max_commits < 0:
        msg = "drift `max_commits` must be a non-negative integer"
        raise ConfigError(msg)
    return Drift(max_commits=max_commits)


def _parse_boundaries(raw: object) -> tuple[str, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, dict):
        msg = "`boundaries` must be a mapping with `cmd`"
        raise ConfigError(msg)
    return _argv(raw.get("cmd"), "boundaries")


def _parse_part(name: str, raw: object) -> Part:
    if not isinstance(raw, dict):
        msg = f"part '{name}' must be a mapping with `present` or `exempt`"
        raise ConfigError(msg)
    present, exempt = raw.get("present"), raw.get("exempt")
    if (present is None) == (exempt is None):
        msg = f"part '{name}' needs exactly one of `present` and `exempt`"
        raise ConfigError(msg)
    if present is not None:
        if not isinstance(present, list) or not present or not all(isinstance(p, str) for p in present):
            msg = f"part '{name}': `present` must be a non-empty list of paths"
            raise ConfigError(msg)
        return Part(name, present=tuple(present))
    if not isinstance(exempt, str) or not exempt.strip():
        msg = f"part '{name}': `exempt` needs a reason"
        raise ConfigError(msg)
    return Part(name, exempt=exempt.strip())


BADGES = ("ci", "version", "license")
REGISTRIES = ("pypi", "crates", "npm")


def _str(raw: dict[str, object], key: str) -> str:
    value = raw.get(key, "")
    if not isinstance(value, str):
        msg = f"masthead `{key}` must be a string"
        raise ConfigError(msg)
    return value


def _parse_links(raw: object) -> tuple[Link, ...]:
    links: list[Link] = []
    for item in raw or []:  # type: ignore[attr-defined]
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("text"), str)
            or not isinstance(item.get("url"), str)
        ):
            msg = "masthead `links` entries need `text` and `url`"
            raise ConfigError(msg)
        links.append(Link(item["text"], item["url"]))
    return tuple(links)


def _animation(raw: dict[str, object]) -> tuple[str, str]:
    animated, dark = _str(raw, "logo_animated"), _str(raw, "logo_animated_dark")
    if dark and not animated:
        msg = "masthead `logo_animated_dark` needs `logo_animated`"
        raise ConfigError(msg)
    return animated, dark


def _parse_masthead(raw: object) -> Masthead | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        msg = "`masthead` must be a mapping"
        raise ConfigError(msg)
    logo = _str(raw, "logo")
    if not logo:
        msg = "masthead needs `logo` (a path to an image)"
        raise ConfigError(msg)
    height = raw.get("height", 64)
    if not isinstance(height, int) or isinstance(height, bool) or height <= 0:
        msg = "masthead `height` must be a positive integer"
        raise ConfigError(msg)
    badges = raw.get("badges", [])
    if not isinstance(badges, list) or not set(badges) <= set(BADGES):
        msg = f"masthead `badges` must be a list from: {', '.join(BADGES)}"
        raise ConfigError(msg)
    registry = _str(raw, "registry")
    if registry and registry.split(":", 1)[0] not in REGISTRIES:
        msg = f"masthead `registry` must look like `pypi:<name>` ({', '.join(REGISTRIES)})"
        raise ConfigError(msg)
    repo = _str(raw, "repo")
    if ("ci" in badges or "license" in badges) and "/" not in repo:
        msg = "masthead badges ci and license need `repo: <owner>/<name>`"
        raise ConfigError(msg)
    if "version" in badges and not registry:
        msg = "masthead badge version needs `registry: <pypi|crates|npm>:<name>`"
        raise ConfigError(msg)
    uses = raw.get("uses", [])
    if not isinstance(uses, list) or not all(isinstance(u, str) and u in TOOLS for u in uses):
        msg = f"masthead `uses` must be a list from: {', '.join(TOOLS)}"
        raise ConfigError(msg)
    animated, animated_dark = _animation(raw)
    return Masthead(
        uses=tuple(uses),
        logo=logo,
        logo_dark=_str(raw, "logo_dark"),
        logo_animated=animated,
        logo_animated_dark=animated_dark,
        alt=_str(raw, "alt"),
        height=height,
        tagline=_str(raw, "tagline"),
        repo=repo,
        registry=registry,
        badges=tuple(badges),
        links=_parse_links(raw.get("links")),
        needs=bool(raw.get("needs", False)),
    )


def load(root: Path) -> Dossier:
    """Read and validate `<root>/dossier.yaml`."""
    path = root / FILE_NAME
    try:
        if not path.is_file():
            msg = f"{FILE_NAME} not found"
            raise ConfigError(msg)
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError) as exc:
        msg = f"{FILE_NAME} could not be read: {exc}"
        raise ConfigError(msg) from exc
    except yaml.YAMLError as exc:
        msg = f"{FILE_NAME} is not valid YAML: {exc}"
        raise ConfigError(msg) from exc
    if not isinstance(data, dict):
        msg = f"{FILE_NAME} must be a mapping"
        raise ConfigError(msg)
    if data.get("schema") != SCHEMA:
        msg = f"schema must be {SCHEMA}, got {data.get('schema')!r}"
        raise ConfigError(msg)
    kind = data.get("kind")
    if kind not in KINDS:
        msg = f"kind must be one of {', '.join(KINDS)}, got {kind!r}"
        raise ConfigError(msg)
    raw_parts = data.get("parts")
    if not isinstance(raw_parts, dict):
        msg = "`parts` must be a mapping"
        raise ConfigError(msg)
    unknown = sorted(set(raw_parts) - set(PARTS))
    if unknown:
        msg = f"unknown part(s): {', '.join(map(str, unknown))} (known: {', '.join(PARTS)})"
        raise ConfigError(msg)
    return Dossier(
        kind=kind,
        parts={n: _parse_part(n, r) for n, r in raw_parts.items()},
        generated=_parse_generated(data.get("generated")),
        boundaries=_parse_boundaries(data.get("boundaries")),
        masthead=_parse_masthead(data.get("masthead")),
        drift=_parse_drift(data.get("drift")),
    )
