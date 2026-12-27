"""Reader for `dossier.yaml` (schema 1)."""

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from dossier.model import as_list, as_map, parse_yaml
from dossier.wiring import TOOLS

SCHEMA = 1
KINDS = ("cli", "library", "web", "service")
PARTS = ("identity", "purpose", "reasoning", "design", "contract", "trust", "help", "agents")
# part -> (template file, destination); `{id}` in a destination is the decision id.
TEMPLATES: dict[str, tuple[tuple[str, str], ...]] = {
    "dossier": (("dossier.yaml", "dossier.yaml"),),
    "purpose": (("WHY.md", "WHY.md"),),
    "reasoning": (("decision.md", "docs/decisions/{id}.md"),),
    "design": (("ARCHITECTURE.md", "ARCHITECTURE.md"), ("user-stories.md", "docs/user-stories.md")),
    "contract": (("CHANGELOG.md", "CHANGELOG.md"),),
    "trust": (("SECURITY.md", "SECURITY.md"),),
    "help": (("CONTRIBUTING.md", "CONTRIBUTING.md"),),
    "agents": (("AGENTS.md", "AGENTS.md"),),
}
# Parts a kind must list (present, or exempt with a reason). Every kind needs all eight today;
# the table is per kind so a later release can relax one without changing the reader.
REQUIRED: dict[str, tuple[str, ...]] = dict.fromkeys(KINDS, PARTS)
# `profile: internal` (a private repo) asks for less; `recovery` is a part only with a `profile` key.
PROFILES = ("public", "internal")
RECOVERY = "recovery"
# `version: tag`: the release tag is the only version source (a repo with no manifest)
TAG_VERSION = "tag"
OPERATED_KINDS = ("web", "service")
INTERNAL_REQUIRED = ("purpose", "agents")
INTERNAL_OPERATED = ("design", RECOVERY)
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


README_BLOCKS = ("badges", "install", "commands", "docs", "features")


@dataclass(frozen=True)
class Readme:
    """The optional `readme:` section: which README blocks `dossier readme` writes."""

    blocks: tuple[str, ...]
    repo: str = ""
    docs_url: str = ""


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
    readme: Readme | None = None
    profile: str = "public"
    version: str = ""

    @property
    def internal(self) -> bool:
        """Whether the file selects the smaller set for private repos."""
        return self.profile == "internal"

    @property
    def required(self) -> tuple[str, ...]:
        """Parts this file must list, by profile and kind."""
        if not self.internal:
            return REQUIRED[self.kind]
        return INTERNAL_REQUIRED + (INTERNAL_OPERATED if self.kind in OPERATED_KINDS else ())


def is_internal(root: Path) -> bool:
    """Whether `<root>/dossier.yaml` selects the internal profile; False when missing or broken."""
    try:
        return load(root).internal
    except ConfigError:
        return False


def _argv(raw: object, where: str) -> tuple[str, ...]:
    words = as_list(raw)
    if not words or not all(isinstance(w, str) and w for w in words):
        msg = f"{where}: `cmd` must be a non-empty list of words (no shell)"
        raise ConfigError(msg)
    return tuple(str(w) for w in words)


def _parse_generated(raw: object) -> tuple[Generated, ...]:
    if raw is None:
        return ()
    items = as_list(raw)
    if items is None:
        msg = "`generated` must be a list of {path, cmd}"
        raise ConfigError(msg)
    out: list[Generated] = []
    for i, item in enumerate(items, start=1):
        entry = as_map(item)
        path = None if entry is None else entry.get("path")
        if entry is None or not isinstance(path, str):
            msg = f"generated entry {i} needs `path` and `cmd`"
            raise ConfigError(msg)
        block = entry.get("block", "")
        if not isinstance(block, str) or (
            "block" in entry and not re.fullmatch(r"[a-z0-9][a-z0-9-]*", block)
        ):
            msg = f"generated entry {i}: `block` must be a name of lower-case letters, digits and `-`"
            raise ConfigError(msg)
        out.append(Generated(path, _argv(entry.get("cmd"), f"generated entry {i}"), block))
    return tuple(out)


def _parse_drift(raw: object) -> Drift | None:
    if raw is None:
        return None
    mapping = as_map(raw)
    if mapping is None:
        msg = "`drift` must be a mapping with `max_commits`"
        raise ConfigError(msg)
    max_commits = mapping.get("max_commits")
    if max_commits is None:
        return Drift()
    if not isinstance(max_commits, int) or isinstance(max_commits, bool) or max_commits < 0:
        msg = "drift `max_commits` must be a non-negative integer"
        raise ConfigError(msg)
    return Drift(max_commits=max_commits)


def _parse_boundaries(raw: object) -> tuple[str, ...]:
    if raw is None:
        return ()
    mapping = as_map(raw)
    if mapping is None:
        msg = "`boundaries` must be a mapping with `cmd`"
        raise ConfigError(msg)
    return _argv(mapping.get("cmd"), "boundaries")


def _parse_part(name: str, raw: object) -> Part:
    mapping = as_map(raw)
    if mapping is None:
        msg = f"part '{name}' must be a mapping with `present` or `exempt`"
        raise ConfigError(msg)
    present, exempt = mapping.get("present"), mapping.get("exempt")
    if (present is None) == (exempt is None):
        msg = f"part '{name}' needs exactly one of `present` and `exempt`"
        raise ConfigError(msg)
    if present is not None:
        paths = as_list(present)
        if not paths or not all(isinstance(p, str) for p in paths):
            msg = f"part '{name}': `present` must be a non-empty list of paths"
            raise ConfigError(msg)
        return Part(name, present=tuple(str(p) for p in paths))
    if not isinstance(exempt, str) or not exempt.strip():
        msg = f"part '{name}': `exempt` needs a reason"
        raise ConfigError(msg)
    return Part(name, exempt=exempt.strip())


BADGES = ("ci", "version", "license")
REGISTRIES = ("pypi", "crates", "npm")


def _str(raw: dict[object, object], key: str) -> str:
    value = raw.get(key, "")
    if not isinstance(value, str):
        msg = f"masthead `{key}` must be a string"
        raise ConfigError(msg)
    return value


def _parse_links(raw: object) -> tuple[Link, ...]:
    links: list[Link] = []
    items = as_list(raw) if raw else []
    if items is None:
        msg = "masthead `links` entries need `text` and `url`"
        raise ConfigError(msg)
    for item in items:
        entry = as_map(item)
        text = None if entry is None else entry.get("text")
        url = None if entry is None else entry.get("url")
        if not isinstance(text, str) or not isinstance(url, str):
            msg = "masthead `links` entries need `text` and `url`"
            raise ConfigError(msg)
        links.append(Link(text, url))
    return tuple(links)


def _animation(raw: dict[object, object]) -> tuple[str, str]:
    animated, dark = _str(raw, "logo_animated"), _str(raw, "logo_animated_dark")
    if dark and not animated:
        msg = "masthead `logo_animated_dark` needs `logo_animated`"
        raise ConfigError(msg)
    return animated, dark


def _parse_masthead(raw: object) -> Masthead | None:
    if raw is None:
        return None
    raw = as_map(raw)
    if raw is None:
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
    badges = as_list(raw.get("badges", []))
    if badges is None or not all(isinstance(b, str) and b in BADGES for b in badges):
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
    uses = as_list(raw.get("uses", []))
    if uses is None or not all(isinstance(u, str) and u in TOOLS for u in uses):
        msg = f"masthead `uses` must be a list from: {', '.join(TOOLS)}"
        raise ConfigError(msg)
    animated, animated_dark = _animation(raw)
    return Masthead(
        uses=tuple(str(u) for u in uses),
        logo=logo,
        logo_dark=_str(raw, "logo_dark"),
        logo_animated=animated,
        logo_animated_dark=animated_dark,
        alt=_str(raw, "alt"),
        height=height,
        tagline=_str(raw, "tagline"),
        repo=repo,
        registry=registry,
        badges=tuple(str(b) for b in badges),
        links=_parse_links(raw.get("links")),
        needs=bool(raw.get("needs", False)),
    )


def _parse_readme(raw: object, masthead: Masthead | None) -> Readme | None:
    if raw is None:
        return None
    mapping = as_map(raw)
    if mapping is None:
        msg = "`readme` must be a mapping with `blocks`"
        raise ConfigError(msg)
    blocks = as_list(mapping.get("blocks"))
    if not blocks or not all(isinstance(b, str) and b in README_BLOCKS for b in blocks):
        msg = f"readme `blocks` must be a non-empty list from: {', '.join(README_BLOCKS)}"
        raise ConfigError(msg)
    repo = mapping.get("repo", masthead.repo if masthead else "")
    docs_url = mapping.get("docs_url", "")
    if not isinstance(repo, str) or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        msg = "readme needs `repo: <owner>/<name>` (or `masthead.repo`)"
        raise ConfigError(msg)
    if not isinstance(docs_url, str) or (docs_url and not re.fullmatch(r"https://[^\s()<>]+", docs_url)):
        msg = "readme `docs_url` must be an https URL"
        raise ConfigError(msg)
    return Readme(tuple(dict.fromkeys(str(b) for b in blocks)), repo, docs_url)


def _parse_version(data: dict[object, object]) -> str:
    version = data.get("version", "")
    if version not in ("", TAG_VERSION):
        msg = f"version must be {TAG_VERSION} or absent, got {version!r}"
        raise ConfigError(msg)
    return str(version)


def load(root: Path) -> Dossier:
    """Read and validate `<root>/dossier.yaml`."""
    path = root / FILE_NAME
    try:
        if not path.is_file():
            msg = f"{FILE_NAME} not found: write one with `dossier new dossier`"
            raise ConfigError(msg)
        loaded = parse_yaml(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError) as exc:
        msg = f"{FILE_NAME} could not be read: {exc}"
        raise ConfigError(msg) from exc
    except yaml.YAMLError as exc:
        msg = f"{FILE_NAME} is not valid YAML: {exc}"
        raise ConfigError(msg) from exc
    data = as_map(loaded)
    if data is None:
        msg = f"{FILE_NAME} must be a mapping"
        raise ConfigError(msg)
    if data.get("schema") != SCHEMA:
        msg = f"schema must be {SCHEMA}, got {data.get('schema')!r}"
        raise ConfigError(msg)
    kind = data.get("kind")
    if not isinstance(kind, str) or kind not in KINDS:
        msg = f"kind must be one of {', '.join(KINDS)}, got {kind!r}"
        raise ConfigError(msg)
    raw_parts = as_map(data.get("parts"))
    if raw_parts is None:
        msg = "`parts` must be a mapping"
        raise ConfigError(msg)
    profile = data.get("profile", "public")
    if not isinstance(profile, str) or profile not in PROFILES:
        msg = f"profile must be one of {', '.join(PROFILES)}, got {profile!r}"
        raise ConfigError(msg)
    version = _parse_version(data)
    known = (*PARTS, RECOVERY) if "profile" in data else PARTS
    unknown = sorted(str(k) for k in raw_parts if k not in known)
    if unknown:
        msg = f"unknown part(s): {', '.join(unknown)} (known: {', '.join(known)})"
        raise ConfigError(msg)
    masthead = _parse_masthead(data.get("masthead"))
    return Dossier(
        kind=kind,
        profile=profile,
        version=version,
        parts={str(n): _parse_part(str(n), r) for n, r in raw_parts.items()},
        generated=_parse_generated(data.get("generated")),
        boundaries=_parse_boundaries(data.get("boundaries")),
        masthead=masthead,
        readme=_parse_readme(data.get("readme"), masthead),
        drift=_parse_drift(data.get("drift")),
    )
