import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from dossier import config, masthead
from dossier.cli import app

FIXTURES = Path(__file__).parent / "fixtures" / "masthead"
REPOS = ("ui", "needs", "rustlib")
runner = CliRunner()


def _copy(tmp_path: Path, name: str) -> Path:
    dest = tmp_path / name
    shutil.copytree(FIXTURES / name, dest)
    return dest


@pytest.mark.parametrize("name", REPOS)
def test_update_matches_golden(tmp_path: Path, name: str) -> None:
    root = _copy(tmp_path, name)
    result = runner.invoke(app, ["masthead", "update", "--root", str(root)])
    assert result.exit_code == 0, result.output
    assert (root / "README.md").read_text(encoding="utf-8") == (FIXTURES / name / "expected.md").read_text(
        encoding="utf-8"
    )


@pytest.mark.parametrize("name", REPOS)
def test_check_passes_on_golden_and_update_is_idempotent(tmp_path: Path, name: str) -> None:
    root = _copy(tmp_path, name)
    shutil.copy(FIXTURES / name / "expected.md", root / "README.md")
    assert runner.invoke(app, ["masthead", "check", "--root", str(root)]).exit_code == 0
    again = runner.invoke(app, ["masthead", "update", "--root", str(root)])
    assert "current" in again.output
    assert (root / "README.md").read_text(encoding="utf-8") == (FIXTURES / name / "expected.md").read_text(
        encoding="utf-8"
    )


@pytest.mark.parametrize("name", REPOS)
def test_check_fails_on_drift_with_a_diff(tmp_path: Path, name: str) -> None:
    root = _copy(tmp_path, name)
    text = (FIXTURES / name / "expected.md").read_text(encoding="utf-8")
    (root / "README.md").write_text(text.replace("**", "*", 1), encoding="utf-8")
    result = runner.invoke(app, ["masthead", "check", "--root", str(root)])
    assert result.exit_code == 1
    assert "dossier masthead update" in result.output
    assert "--- README (now)" in result.output


def test_check_fails_when_the_block_is_missing(tmp_path: Path) -> None:
    root = _copy(tmp_path, "rustlib")
    assert runner.invoke(app, ["masthead", "check", "--root", str(root)]).exit_code == 1


def test_dark_logo_is_a_picture_source(tmp_path: Path) -> None:
    root = _copy(tmp_path, "needs")
    runner.invoke(app, ["masthead", "update", "--root", str(root)])
    text = (root / "README.md").read_text(encoding="utf-8")
    assert '<source media="(prefers-color-scheme: dark)" srcset="logo-dark.svg">' in text
    assert '<img src="logo.svg"' in text


def test_no_masthead_section_is_unknown(tmp_path: Path) -> None:
    (tmp_path / "dossier.yaml").write_text("schema: 1\nkind: cli\nparts: {}\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("# x\n", encoding="utf-8")
    result = runner.invoke(app, ["masthead", "check", "--root", str(tmp_path)])
    assert result.exit_code == 2
    assert "no `masthead:` section" in result.output


def test_unmatched_marker_is_unknown(tmp_path: Path) -> None:
    root = _copy(tmp_path, "rustlib")
    (root / "README.md").write_text("# x\n\n<!-- masthead:start -->\n", encoding="utf-8")
    assert runner.invoke(app, ["masthead", "update", "--root", str(root)]).exit_code == 2


def test_unknown_action_is_bad_usage(tmp_path: Path) -> None:
    assert runner.invoke(app, ["masthead", "nope", "--root", str(tmp_path)]).exit_code == 2


@pytest.mark.parametrize(
    ("section", "message"),
    [
        ("masthead: {badges: [ci]}", "needs `repo`"),
        ("masthead: {badges: [bogus]}", "badges"),
        ("masthead: {logo_dark: a.svg}", "needs `logo`"),
        ("masthead: {logo_animated: a.svg}", "static `logo`"),
        ("masthead: {tagline: ''}", "non-empty"),
        ("masthead: {colour: red}", "unknown key"),
        ("masthead: {height: 0}", "positive"),
        ("masthead: {links: [{label: x}]}", "label` and `url"),
    ],
)
def test_bad_section_is_rejected(tmp_path: Path, section: str, message: str) -> None:
    (tmp_path / "dossier.yaml").write_text(
        f"schema: 1\nkind: cli\nparts: {{}}\n{section}\n", encoding="utf-8"
    )
    with pytest.raises(config.ConfigError, match=message):
        config.load(tmp_path)


def test_missing_needs_file_is_an_error(tmp_path: Path) -> None:
    root = _copy(tmp_path, "needs")
    (root / "needs.yaml").unlink()
    mh = config.load(root).masthead
    assert mh is not None
    with pytest.raises(masthead.MastheadError, match="needs file not found"):
        masthead.check(root, mh)
