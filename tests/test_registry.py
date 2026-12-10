import shutil
from pathlib import Path

from typer.testing import CliRunner

from dossier import registry
from dossier.cli import app
from dossier.model import Status

FIXTURES = Path(__file__).parent / "fixtures" / "registry"
runner = CliRunner()


def _repo(tmp_path: Path, name: str) -> Path:
    return Path(shutil.copytree(FIXTURES / name, tmp_path / name))


def test_fail_names_file_and_line() -> None:
    msg = registry.check(FIXTURES / "fail").message
    assert "README.md:3: relative target logo.svg" in msg


def test_every_link_form_is_found_and_code_is_skipped() -> None:
    text = (
        "[![ci](a.svg)](ci.yml) and `[code](no.md)`\n"
        "<img src=\"b.png\"> <a href='c.md'>c</a>\n"
        '<source srcset="d.svg 1x, e.svg 2x">\n'
        "[ref]: f.md\n"
        "```\n[fenced](no.md)\n```"
    )
    found = [t for _, t in registry.targets(text)]
    assert found == ["a.svg", "ci.yml", "b.png", "c.md", "d.svg", "e.svg", "f.md"]


def test_stale_copy_fails_and_write_repairs_it(tmp_path: Path) -> None:
    root = _repo(tmp_path, "pass")
    (root / "README.md").write_text("# demo\n\n[new](docs/new.md)\n", encoding="utf-8")
    assert "out of date" in registry.check(root).message
    assert registry.write(root) == (["README.registry.md"], [])
    assert registry.check(root).status is Status.OK
    assert "blob/v1.0.0/docs/new.md" in (root / "README.registry.md").read_text(encoding="utf-8")


def test_workspace_crates_and_maturin_share_one_copy(tmp_path: Path) -> None:
    root = _repo(tmp_path, "fail")
    (root / "Cargo.toml").write_text(
        '[workspace.package]\nversion = "2.0.0"\nrepository = "https://github.com/acme/demo.git"\n',
        encoding="utf-8",
    )
    crate = root / "crates" / "demo"
    (crate / "Cargo.toml").write_text(
        '[package]\nname = "demo"\nversion.workspace = true\nrepository.workspace = true\n'
        'readme = "../../README.registry.md"\n',
        encoding="utf-8",
    )
    (crate / "pyproject.toml").write_text(
        '[project]\nname = "demo"\ndynamic = ["version"]\nreadme = "../../README.registry.md"\n',
        encoding="utf-8",
    )
    assert registry.write(root) == (["README.registry.md"], [])
    assert registry.check(root).status is Status.OK
    copy = (root / "README.registry.md").read_text(encoding="utf-8")
    assert "raw.githubusercontent.com/acme/demo/v2.0.0/logo.svg" in copy


def test_private_packages_are_not_published(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("[x](x.md)\n", encoding="utf-8")
    (tmp_path / "Cargo.toml").write_text('[package]\nname = "a"\npublish = false\n', encoding="utf-8")
    assert registry.check(tmp_path).status is Status.OK


def test_probe_reports_dead_and_unasked(tmp_path: Path) -> None:
    root = _repo(tmp_path, "pass")
    assert registry.probe(root, lambda _: 200).status is Status.OK
    assert registry.probe(root, lambda _: 404).status is Status.FAIL
    assert registry.probe(root, lambda _: 0).status is Status.UNKNOWN


def test_cli_write_then_check(tmp_path: Path) -> None:
    root = _repo(tmp_path, "pass")
    (root / "README.registry.md").unlink()
    assert runner.invoke(app, ["registry", "--root", str(root)]).exit_code == 1
    assert runner.invoke(app, ["registry", "--root", str(root), "--write"]).exit_code == 0
    assert runner.invoke(app, ["registry", "--root", str(root)]).exit_code == 0
