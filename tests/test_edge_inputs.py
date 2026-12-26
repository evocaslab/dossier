"""Inputs at the edge of what the checks read: paths, links, markers and broken files."""

from pathlib import Path

import pytest

from dossier import boundaries, config, contracts, quality, util
from dossier.checks import CHECKS
from dossier.model import Status

DOSSIER = "schema: 1\nkind: cli\nparts: {}\n"


def _put(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(text, encoding="utf-8")
    return path


def test_quality_write_skips_markers_that_are_only_mentioned(tmp_path: Path) -> None:
    mention = "The table sits between `<!-- quality-index:start -->` and `<!-- quality-index:end -->`."
    example = "```md\n<!-- quality-index:start -->\n<!-- quality-index:end -->\n```"
    head = f"# Quality\n\n{mention}\n\n{example}\n\n<!-- quality-index:start -->"
    page = _put(tmp_path, "docs/quality.md", f"{head}\n<!-- quality-index:end -->\n")
    assert quality.write(tmp_path)
    written = page.read_text(encoding="utf-8")
    assert written.startswith(f"{head}\n\n| Id |")


def test_a_command_with_a_path_is_looked_up_in_the_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _put(tmp_path, "repo/scripts/gen.sh", "#!/bin/sh\necho made\n").chmod(0o755)
    root = tmp_path / "repo"
    monkeypatch.chdir(tmp_path)
    made = contracts.render(root, config.Generated("out.txt", ("./scripts/gen.sh",), ""))
    assert made.output == "made\n"
    _ = _put(root, "dossier.yaml", f"{DOSSIER}boundaries:\n  cmd: [./scripts/gen.sh]\n")
    assert boundaries.check(root).status is Status.OK


def test_a_linked_image_gives_the_link_and_the_image() -> None:
    line = "[![ci](ok.svg)](docs/missing.md)"
    assert sorted(util.link_targets(line)) == ["docs/missing.md", "ok.svg"]


def test_links_resolve_queries_escapes_and_root_paths(tmp_path: Path) -> None:
    _ = _put(tmp_path, "docs/my guide.md", "# Guide\n")
    _ = _put(tmp_path, "docs/page.md", "[a](my%20guide.md?raw=true#guide) [b](/docs/my%20guide.md)\n")
    assert CHECKS["links"](tmp_path).status is Status.OK
    _ = _put(tmp_path, "docs/page.md", f"[c]({tmp_path.as_posix()}/docs/page.md)\n")
    assert CHECKS["links"](tmp_path).status is Status.FAIL


@pytest.mark.parametrize(
    ("name", "text"),
    [("pyproject.toml", "[project\n"), ("package.json", "{"), ("Cargo.toml", "version =\n")],
)
def test_a_broken_manifest_is_unknown_to_contracts(name: str, text: str, tmp_path: Path) -> None:
    _ = _put(tmp_path, name, text)
    assert CHECKS["contracts"](tmp_path).status is Status.UNKNOWN


@pytest.mark.parametrize(("text", "status"), [("[tool\n", Status.UNKNOWN), ("tool = 1\n", Status.UNKNOWN)])
def test_a_broken_pyproject_is_unknown_to_boundaries(text: str, status: Status, tmp_path: Path) -> None:
    _ = _put(tmp_path, "pyproject.toml", text)
    assert boundaries.check(tmp_path).status is status


def test_a_badge_that_is_not_a_word_is_a_config_error(tmp_path: Path) -> None:
    _ = _put(tmp_path, "dossier.yaml", f"{DOSSIER}masthead:\n  logo: x.svg\n  badges: [{{ci: true}}]\n")
    with pytest.raises(config.ConfigError, match="badges"):
        _ = config.load(tmp_path)
