"""Reader for `dossier.yaml` (schema 1)."""

from dataclasses import dataclass, field
from pathlib import Path

import yaml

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
    """A file the repo renders from its code: `cmd` (argv, no shell) prints its content."""

    path: str
    cmd: tuple[str, ...]


BADGES = ("ci", "version", "license", "pypi", "crates", "npm")
_MASTHEAD_TEXT = (
    "logo",
    "logo_dark",
    "logo_animated",
    "logo_animated_dark",
    "alt",
    "tagline",
    "repo",
    "ci_workflow",
    "package",
    "license",
    "needs",
    "needs_context",
    "readme",
)
_MASTHEAD_KEYS = (*_MASTHEAD_TEXT, "height", "badges", "links")
_BADGE_NEEDS = {"ci": "repo", "license": "license", "pypi": "package", "crates": "package", "npm": "package"}


@dataclass(frozen=True)
class Masthead:
    """The `masthead:` section: what `dossier masthead` writes between the README markers."""

    logo: str = ""
    logo_dark: str = ""
    logo_animated: str = ""
    logo_animated_dark: str = ""
    alt: str = ""
    tagline: str = ""
    repo: str = ""
    ci_workflow: str = "ci.yml"
    package: str = ""
    license: str = ""
    needs: str = ""
    needs_context: str = "run"
    readme: str = "README.md"
    height: int = 64
    badges: tuple[str, ...] = ()
    links: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Dossier:
    """The parsed file."""

    kind: str
    parts: dict[str, Part] = field(default_factory=dict)
    generated: tuple[Generated, ...] = ()
    boundaries: tuple[str, ...] = ()
    masthead: Masthead | None = None


def _parse_links(raw: object) -> tuple[tuple[str, str], ...]:
    if raw is None:
        return ()
    if not isinstance(raw, list):
        msg = "masthead `links` must be a list of {label, url}"
        raise ConfigError(msg)
    out: list[tuple[str, str]] = []
    for i, item in enumerate(raw, start=1):
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("label"), str)
            or not isinstance(item.get("url"), str)
        ):
            msg = f"masthead link {i} needs `label` and `url` (strings)"
            raise ConfigError(msg)
        out.append((item["label"], item["url"]))
    return tuple(out)


def _parse_masthead(raw: object) -> Masthead | None:  # noqa: C901 (one flat validation of a small mapping)
    if raw is None:
        return None
    if not isinstance(raw, dict):
        msg = "`masthead` must be a mapping"
        raise ConfigError(msg)
    unknown = sorted(set(raw) - set(_MASTHEAD_KEYS))
    if unknown:
        msg = f"masthead: unknown key(s): {', '.join(map(str, unknown))} (known: {', '.join(_MASTHEAD_KEYS)})"
        raise ConfigError(msg)
    text: dict[str, str] = {}
    for key in _MASTHEAD_TEXT:
        value = raw.get(key)
        if value is None:
            continue
        if not isinstance(value, str) or not value.strip():
            msg = f"masthead `{key}` must be a non-empty string"
            raise ConfigError(msg)
        text[key] = value.strip()
    height = raw.get("height", Masthead.height)
    if not isinstance(height, int) or isinstance(height, bool) or height <= 0:
        msg = "masthead `height` must be a positive integer"
        raise ConfigError(msg)
    badges = raw.get("badges") or []
    if not isinstance(badges, list) or not all(b in BADGES for b in badges):
        msg = f"masthead `badges` must be a list drawn from {', '.join(BADGES)}"
        raise ConfigError(msg)
    for badge in badges:
        need = _BADGE_NEEDS.get(badge)
        if need and need not in text:
            msg = f"masthead badge '{badge}' needs `{need}`"
            raise ConfigError(msg)
    if "logo_dark" in text and "logo" not in text:
        msg = "masthead `logo_dark` needs `logo`"
        raise ConfigError(msg)
    if ("logo_animated" in text or "logo_animated_dark" in text) and "logo" not in text:
        msg = "masthead animated logos need the static `logo` as the fallback"
        raise ConfigError(msg)
    return Masthead(height=height, badges=tuple(badges), links=_parse_links(raw.get("links")), **text)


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
        out.append(Generated(item["path"], _argv(item.get("cmd"), f"generated entry {i}")))
    return tuple(out)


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


def load(root: Path) -> Dossier:
    """Read and validate `<root>/dossier.yaml`."""
    path = root / FILE_NAME
    if not path.is_file():
        msg = f"{FILE_NAME} not found"
        raise ConfigError(msg)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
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
    )
