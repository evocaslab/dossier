"""`contracts` finds the declared version in a manifest in a sub-folder."""

from pathlib import Path

from dossier.checks import CHECKS
from dossier.contracts import declared_version
from dossier.model import Status


def test_version_is_read_from_a_sub_folder_manifest(tmp_path: Path) -> None:
    _ = (tmp_path / "dossier.yaml").write_text("schema: 1\nkind: cli\nparts: {}\n", encoding="utf-8")
    (tmp_path / "rust").mkdir()
    cargo = tmp_path / "rust" / "Cargo.toml"
    _ = cargo.write_text('[workspace.package]\nversion = "2.1.0"\n', encoding="utf-8")
    (tmp_path / "app" / "ui").mkdir(parents=True)
    _ = (tmp_path / "app" / "ui" / "package.json").write_text('{"version": "9.9.9"}', encoding="utf-8")
    _ = (tmp_path / "CHANGELOG.md").write_text("## 2.1.0\n", encoding="utf-8")
    # Breadth first: `rust/` (one level down) is read before `app/ui/` (two levels down).
    assert declared_version(tmp_path) == ("2.1.0", "rust/Cargo.toml")
    assert CHECKS["contracts"](tmp_path).status is Status.OK


def test_root_manifest_beats_a_sub_folder_one(tmp_path: Path) -> None:
    _ = (tmp_path / "pyproject.toml").write_text('[project]\nversion = "1.0.0"\n', encoding="utf-8")
    (tmp_path / "rust").mkdir()
    _ = (tmp_path / "rust" / "Cargo.toml").write_text('[package]\nversion = "2.0.0"\n', encoding="utf-8")
    assert declared_version(tmp_path) == ("1.0.0", "pyproject.toml")


def test_vendored_and_hidden_folders_are_not_searched(tmp_path: Path) -> None:
    for name in ("node_modules", ".venv", "target"):
        (tmp_path / name).mkdir()
        _ = (tmp_path / name / "package.json").write_text('{"version": "0.0.1"}', encoding="utf-8")
    assert declared_version(tmp_path) is None
