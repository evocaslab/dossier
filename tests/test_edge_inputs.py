"""Inputs at the edge of what the checks read: paths, links, markers and broken files."""

from pathlib import Path

import pytest

from cli_helper import check_one, run_cli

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
    assert run_cli("quality", "--write", "--root", str(tmp_path)).exit_code == 0
    written = page.read_text(encoding="utf-8")
    assert written.startswith(f"{head}\n\n| Id |")


def test_a_command_with_a_path_is_looked_up_in_the_repo(tmp_path: Path) -> None:
    _put(tmp_path, "repo/scripts/gen.sh", "#!/bin/sh\necho made\n").chmod(0o755)
    root = tmp_path / "repo"
    _ = _put(root, "out.txt", "made\n")
    _ = _put(root, "pyproject.toml", '[project]\nversion = "1.0.0"\n')
    _ = _put(root, "CHANGELOG.md", "## 1.0.0\n")
    _ = _put(
        root,
        "dossier.yaml",
        (
            f"{DOSSIER}generated:\n  - path: out.txt\n    cmd: [./scripts/gen.sh]\n"
            "boundaries:\n  cmd: [./scripts/gen.sh]\n"
        ),
    )
    assert check_one("contracts", root, cwd=tmp_path)[0] == "ok"
    assert check_one("boundaries", root, cwd=tmp_path)[0] == "ok"


def test_a_linked_image_gives_the_link_and_the_image(tmp_path: Path) -> None:
    _ = _put(tmp_path, "README.md", "# T\n\n[![ci](ok.svg)](docs/missing.md)\n")
    status, msg, _ = check_one("links", tmp_path)
    assert status == "fail", msg
    assert "ok.svg" in msg
    assert "docs/missing.md" in msg


def test_links_resolve_queries_escapes_and_root_paths(tmp_path: Path) -> None:
    _ = _put(tmp_path, "docs/my guide.md", "# Guide\n")
    _ = _put(tmp_path, "docs/page.md", "[a](my%20guide.md?raw=true#guide) [b](/docs/my%20guide.md)\n")
    assert check_one("links", tmp_path)[0] == "ok"
    _ = _put(tmp_path, "docs/page.md", f"[c]({tmp_path.as_posix()}/docs/page.md)\n")
    assert check_one("links", tmp_path)[0] == "fail"


@pytest.mark.parametrize(
    ("name", "text"),
    [("pyproject.toml", "[project\n"), ("package.json", "{"), ("Cargo.toml", "version =\n")],
)
def test_a_broken_manifest_is_unknown_to_contracts(name: str, text: str, tmp_path: Path) -> None:
    _ = _put(tmp_path, name, text)
    assert check_one("contracts", tmp_path)[0] == "unknown"


@pytest.mark.parametrize(("text", "status"), [("[tool\n", "unknown"), ("tool = 1\n", "unknown")])
def test_a_broken_pyproject_is_unknown_to_boundaries(text: str, status: str, tmp_path: Path) -> None:
    _ = _put(tmp_path, "pyproject.toml", text)
    assert check_one("boundaries", tmp_path)[0] == status


def test_a_badge_that_is_not_a_word_is_a_config_error(tmp_path: Path) -> None:
    _ = _put(tmp_path, "dossier.yaml", f"{DOSSIER}masthead:\n  logo: x.svg\n  badges: [{{ci: true}}]\n")
    res = run_cli("masthead", "--root", str(tmp_path))
    assert res.exit_code != 0
    assert "badges" in res.output
