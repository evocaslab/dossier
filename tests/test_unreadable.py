"""A file a check cannot read, and the hint for a repo with no config yet."""

from pathlib import Path

from typer.testing import CliRunner

from dossier.checks import CHECKS
from dossier.cli import app

runner = CliRunner()


def test_a_file_that_is_not_utf8_is_unknown_and_named(tmp_path: Path) -> None:
    """One latin-1 page makes its checks `unknown`, names it, and the other checks still run."""
    (tmp_path / "docs").mkdir()
    _ = (tmp_path / "README.md").write_text("# x\n", encoding="utf-8")
    _ = (tmp_path / "docs" / "notes.md").write_bytes(b"# notes\n\ncaf\xe9\n")

    done = runner.invoke(app, ["check", "--root", str(tmp_path)])

    assert done.exit_code != 0
    assert "unknown links: docs/notes.md is not UTF-8 (byte 12)" in done.output
    assert f"summary: {len(CHECKS)}" not in done.output
    assert "summary: " in done.output


def test_a_missing_config_says_how_to_write_one(tmp_path: Path) -> None:
    """The first run of a new repo names the next command."""
    done = runner.invoke(app, ["check", "dossier", "--root", str(tmp_path)])

    assert "dossier new dossier" in done.output
