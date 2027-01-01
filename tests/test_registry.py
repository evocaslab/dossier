import shutil
from pathlib import Path

import pytest

from cli_helper import check_one, run_cli

FIXTURES = Path(__file__).parent / "fixtures" / "registry"


def _repo(tmp_path: Path, name: str) -> Path:
    return Path(shutil.copytree(FIXTURES / name, tmp_path / name))


def test_fail_names_file_and_line() -> None:
    status, msg, _ = check_one("registry", FIXTURES / "fail")
    assert status == "fail", msg
    assert "README.md:3: relative target logo.svg" in msg


def test_registry_rejects_write_with_live(tmp_path: Path) -> None:
    root = _repo(tmp_path, "pass")
    copy = root / "README.registry.md"
    copy.unlink()
    result = run_cli("registry", "--write", "--live", "--root", str(root))
    assert result.exit_code == 2
    assert "--write" in result.stderr
    assert "--live" in result.stderr
    assert not copy.exists()


def test_stale_copy_fails_and_write_repairs_it(tmp_path: Path) -> None:
    root = _repo(tmp_path, "pass")
    _ = (root / "README.md").write_text("# demo\n\n[new](docs/new.md)\n", encoding="utf-8")
    assert "out of date" in check_one("registry", root)[1]
    assert run_cli("registry", "--write", "--root", str(root)).exit_code == 0
    assert check_one("registry", root)[0] == "ok"
    assert "blob/v1.0.0/docs/new.md" in (root / "README.registry.md").read_text(encoding="utf-8")


def test_workspace_crates_and_maturin_share_one_copy(tmp_path: Path) -> None:
    root = _repo(tmp_path, "fail")
    _ = (root / "Cargo.toml").write_text(
        '[workspace.package]\nversion = "2.0.0"\nrepository = "https://github.com/acme/demo.git"\n',
        encoding="utf-8",
    )
    crate = root / "crates" / "demo"
    package = '[package]\nname = "demo"\nversion.workspace = true\nrepository.workspace = true\n'
    readme = 'readme = "../../README.registry.md"\n'
    _ = (crate / "Cargo.toml").write_text(f"{package}{readme}", encoding="utf-8")
    _ = (crate / "pyproject.toml").write_text(
        '[project]\nname = "demo"\ndynamic = ["version"]\nreadme = "../../README.registry.md"\n',
        encoding="utf-8",
    )
    assert run_cli("registry", "--write", "--root", str(root)).exit_code == 0
    assert check_one("registry", root)[0] == "ok"
    copy = (root / "README.registry.md").read_text(encoding="utf-8")
    assert "raw.githubusercontent.com/acme/demo/v2.0.0/logo.svg" in copy


@pytest.mark.parametrize(
    "unpublished", ['publish = false\nreadme = "README.registry.md"\n', "readme = false\n"]
)
def test_maturin_inherits_from_a_cargo_package_that_crates_io_never_shows(
    tmp_path: Path, unpublished: str
) -> None:
    root = _repo(tmp_path, "fail")
    manifest = '[package]\nname = "demo"\nversion = "2.0.0"\nrepository = "https://github.com/acme/demo"\n'
    _ = (root / "Cargo.toml").write_text(manifest + unpublished, encoding="utf-8")
    _ = (root / "pyproject.toml").write_text(
        '[project]\nname = "demo"\ndynamic = ["version"]\nreadme = "README.registry.md"\n', encoding="utf-8"
    )
    for crate in (root / "crates").glob("*/Cargo.toml"):
        crate.unlink()
    res = run_cli("registry", "--write", "--root", str(root))
    assert res.exit_code == 0, res.output
    assert "acme/demo/v2.0.0/" in (root / "README.registry.md").read_text(encoding="utf-8")


def test_private_packages_are_not_published(tmp_path: Path) -> None:
    _ = (tmp_path / "README.md").write_text("[x](x.md)\n", encoding="utf-8")
    _ = (tmp_path / "Cargo.toml").write_text('[package]\nname = "a"\npublish = false\n', encoding="utf-8")
    assert check_one("registry", tmp_path)[0] == "n-a"


def test_cli_write_then_check(tmp_path: Path) -> None:
    root = _repo(tmp_path, "pass")
    (root / "README.registry.md").unlink()
    _, msg, _ = check_one("registry", root)
    assert "README.registry.md: out of date" in msg
    assert "not found" not in msg
    assert run_cli("registry", "--root", str(root)).exit_code == 1
    assert run_cli("registry", "--root", str(root), "--write").exit_code == 0
    assert run_cli("registry", "--root", str(root)).exit_code == 0


@pytest.mark.parametrize("readme", ["", "readme = false\n"])
def test_cargo_without_readme_is_skipped(tmp_path: Path, readme: str) -> None:
    _ = (tmp_path / "Cargo.toml").write_text(f'[package]\nname = "a"\n{readme}', encoding="utf-8")
    if readme:
        _ = (tmp_path / "README.md").write_text("[x](x.md)\n", encoding="utf-8")
    assert check_one("registry", tmp_path)[1] == "no publishable package with a README"


def test_explicit_missing_cargo_readme_is_reported(tmp_path: Path) -> None:
    _ = (tmp_path / "Cargo.toml").write_text(
        '[package]\nname = "a"\nreadme = "missing.md"\n', encoding="utf-8"
    )
    assert "missing.md: named as `readme` but not found" in check_one("registry", tmp_path)[1]


@pytest.mark.parametrize(
    "project",
    [
        "[tool.demo]\n",
        '[project]\nname = "a"\nreadme = {text = "inline"}\n',
        '[project]\nname = "a"\nreadme = "README.md"\nclassifiers = ["Private :: Do Not Upload"]\n',
    ],
)
def test_python_projects_without_published_readme_are_skipped(tmp_path: Path, project: str) -> None:
    _ = (tmp_path / "pyproject.toml").write_text(project, encoding="utf-8")
    assert check_one("registry", tmp_path)[0] == "n-a"


def test_python_readme_file_and_masthead_repository(tmp_path: Path) -> None:
    _ = (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "a"\nreadme = {file = "intro.md"}\n', encoding="utf-8"
    )
    _ = (tmp_path / "intro.md").write_text("[x](x.md)\n", encoding="utf-8")
    _ = (tmp_path / "dossier.yaml").write_text(
        "schema: 1\nkind: cli\nparts: {}\nmasthead:\n  logo: logo.svg\n  repo: acme/demo\n",
        encoding="utf-8",
    )
    status, msg, _ = check_one("registry", tmp_path)
    assert status == "fail", msg
    assert "intro.md:1: relative target x.md" in msg


def test_manifest_discovery_skips_hidden_and_build_dirs(tmp_path: Path) -> None:
    for name in (".hidden", "build"):
        folder = tmp_path / name
        folder.mkdir()
        _ = (folder / "pyproject.toml").write_text(
            '[project]\nname = "a"\nreadme = "README.md"\n', encoding="utf-8"
        )
    assert check_one("registry", tmp_path)[0] == "n-a"


def test_render_preserves_code_and_non_rewritable_targets(tmp_path: Path) -> None:
    source = tmp_path / "README.md"
    text = (
        "[web](https://example.com/docs) [section](#top) [outside](../other.md)\n"
        "```md\n[fenced](example.md)\n```\n"
        "`[inline](example.md)` [docs](guide.md)\n"
        '<img srcset="small.svg 1x , , large.svg 2x">\n'
    )
    _ = source.write_text(text, encoding="utf-8")
    _ = (tmp_path / "pyproject.toml").write_text(
        """[project]
name = "demo"
version = "1"
readme = "README.registry.md"
[project.urls]
Repository = "https://github.com/acme/demo"
""",
        encoding="utf-8",
    )
    assert run_cli("registry", "--write", "--root", str(tmp_path)).exit_code == 0
    github = "https://github.com/acme/demo/blob/v1"
    raw = "https://raw.githubusercontent.com/acme/demo/v1"
    expected = text.replace("](guide.md)", f"]({github}/guide.md)").replace(
        "small.svg 1x , , large.svg 2x", f"{raw}/small.svg 1x , {raw}/large.svg 2x"
    )
    written = (tmp_path / "README.registry.md").read_text(encoding="utf-8")
    assert written.endswith(expected)


def test_copy_needs_source(tmp_path: Path) -> None:
    root = _repo(tmp_path, "pass")
    (root / "README.md").unlink()
    res = run_cli("registry", "--write", "--root", str(root))
    assert res.exit_code != 0
    assert "README.registry.md: no README.md beside it" in res.output


def test_copy_rejects_conflicting_packages(tmp_path: Path) -> None:
    root = _repo(tmp_path, "pass")
    package = '[package]\nname = "a"\nversion = "2.0.0"\nreadme = "README.registry.md"\n'
    repository = 'repository = "https://github.com/acme/demo"\n'
    _ = (root / "Cargo.toml").write_text(f"{package}{repository}", encoding="utf-8")
    res = run_cli("registry", "--write", "--root", str(root))
    assert res.exit_code != 0
    assert "README.registry.md: its packages differ in version or repository" in res.output


@pytest.mark.parametrize(
    "metadata",
    ['version = "1.0.0"\n', '[project.urls]\nRepository = "https://github.com/acme/demo"\n'],
)
def test_copy_requires_version_and_repository(tmp_path: Path, metadata: str) -> None:
    root = _repo(tmp_path, "pass")
    _ = (root / "pyproject.toml").write_text(
        f'[project]\nname = "demo"\nreadme = "README.registry.md"\n{metadata}', encoding="utf-8"
    )
    res = run_cli("registry", "--write", "--root", str(root))
    assert res.exit_code != 0
    assert "README.registry.md: needs a version and a GitHub `repository` in the manifest" in res.output


def test_write_fails_when_copy_is_unwritable(tmp_path: Path) -> None:
    root = _repo(tmp_path, "pass")
    copy = root / "README.registry.md"
    copy.unlink()
    copy.mkdir()
    res = run_cli("registry", "--write", "--root", str(root))
    assert res.exit_code == 1
    assert "fail registry:" in res.stdout
    assert "README.registry.md" in res.stdout


def test_repo_root_relative_targets_are_rewritten_and_pass(tmp_path: Path) -> None:
    root = _repo(tmp_path, "pass")
    _ = (root / "README.md").write_text(
        "# demo\n\n[docs](/docs/usage.md#install) ![logo](/brand/logo.svg)\n",
        encoding="utf-8",
    )
    assert run_cli("registry", "--write", "--root", str(root)).exit_code == 0
    assert check_one("registry", root)[0] == "ok"
    copy = (root / "README.registry.md").read_text(encoding="utf-8")
    assert "https://github.com/acme/demo/blob/v1.0.0/docs/usage.md#install" in copy
    assert "https://raw.githubusercontent.com/acme/demo/v1.0.0/brand/logo.svg" in copy


def test_inherited_readme_uses_workspace_root(tmp_path: Path) -> None:
    member = tmp_path / "member"
    member.mkdir()
    _ = (tmp_path / "Cargo.toml").write_text(
        '[workspace]\nmembers = ["member"]\n[workspace.package]\nreadme = "guide.md"\n', encoding="utf-8"
    )
    _ = (member / "Cargo.toml").write_text(
        '[package]\nname = "demo"\nversion = "1.0.0"\nreadme.workspace = true\n', encoding="utf-8"
    )
    _ = (tmp_path / "guide.md").write_text("# Demo\n", encoding="utf-8")
    status, msg, _ = check_one("registry", tmp_path)
    assert status == "ok", msg
