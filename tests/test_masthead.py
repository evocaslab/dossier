import shutil
from pathlib import Path

import pytest

from cli_helper import run_cli

FIXTURES = Path(__file__).parent / "fixtures" / "masthead"
CASES = sorted(p.name for p in FIXTURES.iterdir())
START = "<!-- dossier:masthead:start -->"
END = "<!-- dossier:masthead:end -->"


def _copy(case: str, tmp_path: Path) -> Path:
    dest = tmp_path / case
    _ = shutil.copytree(FIXTURES / case, dest)
    return dest


@pytest.mark.parametrize("case", CASES)
def test_golden_readme_matches_check(case: str) -> None:
    assert run_cli("masthead", "--root", str(FIXTURES / case)).exit_code == 0


@pytest.mark.parametrize("case", CASES)
def test_write_reproduces_the_golden(case: str, tmp_path: Path) -> None:
    root = _copy(case, tmp_path)
    readme = root / "README.md"
    golden = readme.read_text(encoding="utf-8")
    _ = readme.write_text(golden.replace("[![", "[(stale)![", 1), encoding="utf-8")
    assert run_cli("masthead", "--root", str(root)).exit_code == 1
    assert run_cli("masthead", "--write", "--root", str(root)).exit_code == 0
    assert readme.read_text(encoding="utf-8") == golden
    assert run_cli("masthead", "--root", str(root)).exit_code == 0


def test_dark_logo_is_a_picture_with_a_dark_source() -> None:
    assert run_cli("masthead", "--root", str(FIXTURES / "ui")).exit_code == 0
    text = (FIXTURES / "ui" / "README.md").read_text(encoding="utf-8")
    assert 'media="(prefers-color-scheme: dark)" srcset="brand/logo-dark.svg"' in text
    assert '<img src="brand/logo.svg"' in text


def test_animated_logo_keeps_a_static_fallback() -> None:
    text = (FIXTURES / "needs" / "README.md").read_text(encoding="utf-8")
    assert 'media="(prefers-reduced-motion: no-preference)" srcset="brand/logo.webp"' in text
    assert '<img src="brand/logo.svg"' in text


def test_dark_animation_is_matched_before_the_light_one(tmp_path: Path) -> None:
    head = "schema: 1\nkind: cli\nparts: {}\nmasthead:\n  logo: a.svg\n  logo_dark: d.svg\n"
    animated = "  logo_animated: a.webp\n  logo_animated_dark: d.webp\n"
    _ = (tmp_path / "dossier.yaml").write_text(f"{head}{animated}", encoding="utf-8")
    _ = (tmp_path / "README.md").write_text(f"# x\n\n{START}\n{END}\n", encoding="utf-8")
    assert run_cli("masthead", "--write", "--root", str(tmp_path)).exit_code == 0
    rendered = (tmp_path / "README.md").read_text(encoding="utf-8")
    sources = [ln for ln in rendered.splitlines() if "<source" in ln]
    assert [ln.split('srcset="')[1].split('"')[0] for ln in sources] == ["d.webp", "a.webp", "d.svg"]
    assert "(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" in sources[0]


def test_needs_block_lists_required_run_and_develop_tools_only(tmp_path: Path) -> None:
    root = _copy("needs", tmp_path)
    _ = (root / "README.md").write_text(f"# needs\n\n{START}\n{END}\n", encoding="utf-8")
    assert run_cli("masthead", "--write", "--root", str(root)).exit_code == 0
    text = (root / "README.md").read_text(encoding="utf-8")
    assert "Needs: `git`, `uv` ·" in text
    assert "docker" not in text


def test_needs_line_links_the_needs_page_when_it_exists(tmp_path: Path) -> None:
    root = _copy("needs", tmp_path)
    assert run_cli("masthead", "--write", "--root", str(root)).exit_code == 0
    assert "[all needs](docs/needs.md)" in (root / "README.md").read_text(encoding="utf-8")
    (root / "docs" / "needs.md").unlink()
    assert run_cli("masthead", "--write", "--root", str(root)).exit_code == 0
    assert "[all needs]" not in (root / "README.md").read_text(encoding="utf-8")


def test_check_fails_on_a_block_made_before_the_needs_page_existed(tmp_path: Path) -> None:
    root = _copy("needs", tmp_path)
    readme = root / "README.md"
    _ = readme.write_text(
        readme.read_text(encoding="utf-8").replace(" · [all needs](docs/needs.md)", ""), encoding="utf-8"
    )
    assert run_cli("masthead", "--root", str(root)).exit_code == 1


def test_missing_markers_is_unknown(tmp_path: Path) -> None:
    root = _copy("ui", tmp_path)
    _ = (root / "README.md").write_text("# ui\n", encoding="utf-8")
    result = run_cli("masthead", "--root", str(root))
    assert result.exit_code == 2
    assert "markers" in result.output


def test_no_masthead_section_is_unknown(tmp_path: Path) -> None:
    root = _copy("ui", tmp_path)
    _ = (root / "dossier.yaml").write_text("schema: 1\nkind: cli\nparts: {}\n", encoding="utf-8")
    assert run_cli("masthead", "--root", str(root)).exit_code == 2


@pytest.mark.parametrize(
    ("body", "needle"),
    [
        ("logo: x.svg\nbadges: [ci]\n", "need `repo"),
        ("logo: x.svg\nbadges: [version]\n", "needs `registry"),
        ("logo: x.svg\nregistry: gem:x\n", "registry"),
        ("logo: x.svg\nregistry: pypi\n", "registry"),
        ("logo: x.svg\nregistry: 'pypi:'\n", "registry"),
        ("logo: x.svg\nbadges: [ci]\nrepo: owner/\n", "repo"),
        ("logo: x.svg\nbadges: [license]\nrepo: https://github.com/o/r\n", "repo"),
        ("tagline: hi\n", "needs `logo`"),
        ("logo: x.svg\nbadges: [stars]\n", "badges"),
        ("logo: x.svg\nlogo_animated_dark: y.webp\n", "needs `logo_animated`"),
    ],
)
def test_bad_masthead_config_names_the_fix(tmp_path: Path, body: str, needle: str) -> None:
    root = tmp_path
    indented = "".join(f"  {line}\n" for line in body.splitlines())
    _ = (root / "dossier.yaml").write_text(
        f"schema: 1\nkind: cli\nparts: {{}}\nmasthead:\n{indented}", encoding="utf-8"
    )
    res = run_cli("masthead", "--root", str(root))
    assert res.exit_code != 0
    assert needle in res.output


def test_cli_check_and_write_exit_codes(tmp_path: Path) -> None:
    root = _copy("rustlib", tmp_path)
    assert run_cli("masthead", "--root", str(root)).exit_code == 0
    _ = (root / "dossier.yaml").write_text(
        (root / "dossier.yaml").read_text(encoding="utf-8").replace("A Rust library.", "Changed."),
        encoding="utf-8",
    )
    drift = run_cli("masthead", "--root", str(root))
    assert drift.exit_code == 1
    assert "dossier masthead --write" in drift.output
    assert run_cli("masthead", "--write", "--root", str(root)).exit_code == 0
    assert run_cli("masthead", "--root", str(root)).exit_code == 0
