"""README blocks generated from repo facts, between `<!-- dossier:readme-NAME:start/end -->` markers.

Opt-in through the `readme:` section of `dossier.yaml`, which lists the blocks. Only the lines between the
markers are written; the prose around them stays. Nothing is fetched: badge URLs are built from the declared
repo, versions come from the manifest or the release tag, and `commands` asks `just` for the recipe list
(`just --dump` runs no recipe).
"""

import re
import subprocess
import tomllib
from collections.abc import Callable
from pathlib import Path

from dossier import config, contracts, features
from dossier.model import Result, as_list, as_map, dig, parse_json
from dossier.util import fail, license_file, not_applicable, ok, unknown, which

NAME = "readme-current"
README = "README.md"
TIMEOUT_S = 60
RELEASED = re.compile(r"(?m)^## \[?v?\d+\.\d+\.\d+")
DOCS = (
    ("ARCHITECTURE.md", "Architecture"),
    ("docs/user-stories.md", "User stories"),
    ("docs/decisions", "Decisions"),
    ("CHANGELOG.md", "Changelog"),
    ("CONTRIBUTING.md", "Contributing"),
    ("SECURITY.md", "Security"),
)


class ReadmeError(Exception):
    """A block is wrong or cannot be placed; the message says what to fix."""


class CannotTellError(ReadmeError):
    """A tool or a fact is missing, so the block cannot be rendered."""


def _manifest(path: Path) -> dict[str, object]:
    if not path.is_file():
        return {}
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        msg = f"cannot read {path.name}: {exc}"
        raise CannotTellError(msg) from exc


def _license_expression(root: Path) -> str | None:
    """Return the SPDX expression of the manifests when it joins licenses, which GitHub cannot name."""
    package_json = root / "package.json"
    node = None
    if package_json.is_file():
        try:
            node = dig(parse_json(package_json.read_text(encoding="utf-8")), "license")
        except (OSError, ValueError) as exc:
            msg = f"cannot read package.json: {exc}"
            raise CannotTellError(msg) from exc
    cargo = _manifest(root / "Cargo.toml")
    for found in (
        dig(_manifest(root / "pyproject.toml"), "project", "license"),
        dig(cargo, "package", "license"),
        dig(cargo, "workspace", "package", "license"),
        node,
    ):
        if isinstance(found, str):
            return found if " OR " in found or " AND " in found else None
    return None


def _badges(root: Path, _doc: config.Dossier, cfg: config.Readme) -> str:
    base = f"https://github.com/{cfg.repo}"
    out: list[str] = []
    for workflow in ("ci.yml", "check.yml"):
        if (root / ".github/workflows" / workflow).is_file():
            ci = f"{base}/actions/workflows/{workflow}"
            out.append(f"[![CI]({ci}/badge.svg)]({ci})")
            break
    shields = "https://img.shields.io"
    # A tag badge: not every tagged repo has a GitHub release. None before the changelog names a version.
    # From a tracked file, not `git tag`: a shallow CI clone has no tags and must render the same.
    changelog = root / "CHANGELOG.md"
    if changelog.is_file() and RELEASED.search(changelog.read_text(encoding="utf-8", errors="replace")):
        out.append(f"[![Release]({shields}/github/v/tag/{cfg.repo}?sort=semver&label=release)]({base}/tags)")
    expression = _license_expression(root)
    if expression is None:
        image = f"{shields}/github/license/{cfg.repo}"
    else:
        # a static badge reads `-` and `_` as separators, so both are doubled
        label = expression.replace("-", "--").replace("_", "__").replace(" ", "%20")
        image = f"{shields}/badge/license-{label}-blue"
    out.append(f"[![License]({image})]({base}/blob/HEAD/{license_file(root)})")
    python = dig(_manifest(root / "pyproject.toml"), "project", "requires-python")
    if isinstance(python, str):
        label = python.replace(">=", "").strip() + ("+" if python.startswith(">=") else "")
        if label.replace(".", "").rstrip("+").isdigit():
            out.append(f"![Python {label}]({shields}/badge/python-{label.replace('+', '%2B')}-blue)")
    cargo = _manifest(root / "Cargo.toml")
    msrv = dig(cargo, "package", "rust-version") or dig(cargo, "workspace", "package", "rust-version")
    if isinstance(msrv, str):
        out.append(f"![MSRV {msrv}]({shields}/badge/MSRV-{msrv}-blue)")
    if cfg.docs_url:
        out.append(f"[![Docs]({shields}/badge/docs-site-blue)]({cfg.docs_url})")
    workflows = sorted((root / ".github/workflows").glob("*.y*ml"))
    if any("ossf/scorecard-action@" in w.read_text(encoding="utf-8", errors="replace") for w in workflows):
        api = f"api.scorecard.dev/projects/github.com/{cfg.repo}"
        view = f"https://scorecard.dev/viewer/?uri=github.com/{cfg.repo}"
        out.append(f"[![OpenSSF Scorecard](https://{api}/badge)]({view})")
    return " ".join(out)


def _version(root: Path) -> str:
    try:
        found = contracts.declared_version(root)
        # `0.0.0-dev` says the releases are only tags: no such tag exists
        if found is not None and found[0].startswith("0.0.0"):
            found = contracts.tag_version(root)
    except (OSError, ValueError) as exc:
        msg = f"cannot read a version manifest: {exc}"
        raise CannotTellError(msg) from exc
    if found is None:
        msg = "install: no version in a manifest or a release tag"
        raise CannotTellError(msg)
    return found[0]


def _member_package(root: Path, cargo: dict[str, object], repo: str) -> str | None:
    """Pick the package a workspace without a root package is installed by.

    The member named after the repo (with or without the owner's prefix), else the only publishable one.
    """
    names: list[str] = []
    for pattern in as_list(dig(cargo, "workspace", "members")) or []:
        if not isinstance(pattern, str) or Path(pattern).is_absolute() or ".." in Path(pattern).parts:
            continue
        for folder in sorted(root.glob(pattern)):
            package = as_map(_manifest(folder / "Cargo.toml").get("package")) or {}
            name = package.get("name")
            if isinstance(name, str) and package.get("publish") not in (False, []):
                names.append(name)
    owner, _, short = repo.partition("/")
    named = [n for n in names if n in {short, f"{owner}-{short}"}]
    if named:
        return named[0]
    return names[0] if len(names) == 1 else None


def _install(root: Path, doc: config.Dossier, cfg: config.Readme) -> str:
    url = f"https://github.com/{cfg.repo}"
    cargo = _manifest(root / "Cargo.toml")
    python = dig(_manifest(root / "pyproject.toml"), "project", "name")
    rust = dig(cargo, "package", "name") or _member_package(root, cargo, cfg.repo)
    package_json = root / "package.json"
    node = None
    if package_json.is_file():
        try:
            node = dig(parse_json(package_json.read_text(encoding="utf-8")), "name")
        except (OSError, ValueError) as exc:
            msg = f"cannot read package.json: {exc}"
            raise CannotTellError(msg) from exc
    tag = f"v{_version(root)}"
    if isinstance(python, str):
        verb = "uv tool install" if doc.kind == "cli" else "uv add"
        return f'```bash\n{verb} "{python} @ git+{url}@{tag}"\n```'
    if isinstance(rust, str):
        if doc.kind == "cli":
            locked = " --locked" if (root / "Cargo.lock").is_file() else ""
            return f"```bash\ncargo install{locked} --git {url} --tag {tag} {rust}\n```"
        # the dependency key stays the short name when the package carries the owner's prefix
        key = rust.removeprefix(f"{cfg.repo.split('/')[0]}-")
        rename = f'package = "{rust}", ' if key != rust else ""
        return f'```toml\n[dependencies]\n{key} = {{ {rename}git = "{url}", tag = "{tag}" }}\n```'
    if isinstance(node, str):
        verb = "pnpm add -g" if doc.kind == "cli" else "pnpm add"
        return f"```bash\n{verb} github:{cfg.repo}#{tag}\n```"
    msg = (
        "install: needs a package name in pyproject.toml, Cargo.toml (or one workspace member named after "
        "the repo) or package.json"
    )
    raise CannotTellError(msg)


def _recipes(dump: dict[object, object], prefix: str = "") -> list[tuple[str, str]]:
    """(name, doc) of every public recipe with a doc comment, the modules' included."""
    out: list[tuple[str, str]] = []
    for name, raw in (as_map(dump.get("recipes")) or {}).items():
        recipe = as_map(raw) or {}
        hidden = recipe.get("private") or any(a == "private" for a in as_list(recipe.get("attributes")) or [])
        text = recipe.get("doc")
        if not hidden and isinstance(text, str) and text:
            out.append((f"{prefix}{name}", text))
    for name, module in (as_map(dump.get("modules")) or {}).items():
        out.extend(_recipes(as_map(module) or {}, f"{prefix}{name} "))
    return out


def _commands(root: Path, _doc: config.Dossier, _cfg: config.Readme) -> str:
    exe = which(root, "just")
    if exe is None:
        msg = "commands: just is not installed"
        raise CannotTellError(msg)
    try:
        run = subprocess.run(  # noqa: S603 - fixed argv, no shell
            [exe, "--dump", "--dump-format", "json"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            check=False,
        )
        dump = as_map(parse_json(run.stdout)) if run.returncode == 0 else None
    except (subprocess.TimeoutExpired, ValueError) as exc:
        msg = f"commands: just --dump failed: {exc}"
        raise CannotTellError(msg) from exc
    if dump is None:
        msg = "commands: just --dump failed (is there a justfile that parses?)"
        raise CannotTellError(msg)
    rows = [
        f"| `just {name}` | {text.replace('|', chr(92) + '|')} |" for name, text in sorted(_recipes(dump))
    ]
    return "\n".join(["| Command | What it does |", "| --- | --- |", *rows]) if rows else ""


def _docs(root: Path, _doc: config.Dossier, _cfg: config.Readme) -> str:
    return "\n".join(f"- [{title}]({path})" for path, title in DOCS if (root / path).exists())


def _features(root: Path, _doc: config.Dossier, _cfg: config.Readme) -> str:
    try:
        found = features.load(root)
    except features.FeaturesError as exc:
        raise CannotTellError(str(exc)) from exc
    return "\n".join(f"- **{f.name}**: {f.summary}" for f in features.published(found))


_RENDER: dict[str, Callable[[Path, config.Dossier, config.Readme], str]] = {
    "badges": _badges,
    "install": _install,
    "commands": _commands,
    "docs": _docs,
    "features": _features,
}


def splice(text: str, name: str, body: str) -> str:
    """`text` with the block `name` holding `body`; ReadmeError without one proper pair of markers."""
    lines = text.splitlines(keepends=True)
    span = contracts.span(lines, name)
    if span is None:
        msg = (
            f"{README} needs one `<!-- dossier:{name}:start -->` line followed by one "
            f"`<!-- dossier:{name}:end -->` line"
        )
        raise ReadmeError(msg)
    if any(f"<!-- dossier:{name}:" in line for line in body.splitlines()):
        msg = f"block {name} would hold its own marker"
        raise ReadmeError(msg)
    inner = f"\n{body}\n\n" if body else ""
    return "".join(lines[: span[0] + 1]) + inner + "".join(lines[span[1] :])


def expected(root: Path, readme_text: str | None = None) -> tuple[str, str]:
    """Return (current, wanted) README text; `readme_text` stands in for the file."""
    try:
        doc = config.load(root)
    except config.ConfigError as exc:
        raise CannotTellError(str(exc)) from exc
    cfg = doc.readme
    if cfg is None:
        msg = f"{config.FILE_NAME} has no `readme:` section"
        raise CannotTellError(msg)
    if readme_text is None:
        try:
            readme_text = (root / README).read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            msg = f"cannot read {README}: {exc}"
            raise CannotTellError(msg) from exc
    wanted = readme_text
    for block in cfg.blocks:
        wanted = splice(wanted, f"readme-{block}", _RENDER[block](root, doc, cfg))
    return readme_text, wanted


def _lines(text: str) -> list[str]:
    # blank lines around a block's content are Markdown spacing, not a difference
    return [line for line in text.splitlines() if line.strip()]


def wanted(root: Path, current: str) -> str:
    """Return `current` with fresh blocks; unchanged when only blank lines would differ."""
    new = expected(root, current)[1]
    return current if _lines(new) == _lines(current) else new


def check(root: Path) -> Result:
    """`ok` when every declared block matches the repo's facts; `n-a` without a `readme:` section."""
    if not (root / config.FILE_NAME).is_file():
        return not_applicable(NAME, "no README blocks declared")
    try:
        if config.load(root).readme is None:
            return not_applicable(NAME, "no README blocks declared")
        current, fresh = expected(root)
    except (config.ConfigError, CannotTellError) as exc:
        return unknown(NAME, str(exc))
    except ReadmeError as exc:
        return fail(NAME, str(exc))
    if _lines(current) == _lines(fresh):
        return ok(NAME, "README blocks match the repo")
    return fail(NAME, "README blocks differ from the repo's facts; run `dossier readme --write`")


def write(root: Path) -> bool:
    """Rewrite the declared blocks; True when the file changed."""
    current, _ = expected(root)
    fresh = wanted(root, current)
    if current == fresh:
        return False
    path = root / README
    if not path.resolve().is_relative_to(root.resolve()):
        msg = f"{README} points outside the repo; not written"
        raise ReadmeError(msg)
    _ = path.write_text(fresh, encoding="utf-8")
    return True
