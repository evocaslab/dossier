import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from dossier import config, masthead
from dossier.cli import app
from dossier.model import Status

FIXTURES = Path(__file__).parent / "fixtures" / "masthead"
CASES = sorted(p.name for p in FIXTURES.iterdir())
runner = CliRunner()


def _copy(case: str, tmp_path: Path) -> Path:
    dest = tmp_path / case
    _ = shutil.copytree(FIXTURES / case, dest)
    return dest


@pytest.mark.parametrize("case", CASES)
def test_golden_readme_matches_check(case: str) -> None:
    assert masthead.check(FIXTURES / case).status is Status.OK


@pytest.mark.parametrize("case", CASES)
def test_write_reproduces_the_golden(case: str, tmp_path: Path) -> None:
    root = _copy(case, tmp_path)
    readme = root / "README.md"
    golden = readme.read_text(encoding="utf-8")
    _ = readme.write_text(golden.replace("[![", "[(stale)![", 1), encoding="utf-8")
    assert masthead.check(root).status is Status.FAIL
    assert masthead.write(root) is True
    assert readme.read_text(encoding="utf-8") == golden
    assert masthead.write(root) is False


def test_dark_logo_is_a_picture_with_a_dark_source() -> None:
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
    cfg = config.load(tmp_path).masthead
    assert cfg is not None
    sources = [ln for ln in masthead.render(tmp_path, cfg).splitlines() if "<source" in ln]
    assert [ln.split('srcset="')[1].split('"')[0] for ln in sources] == ["d.webp", "a.webp", "d.svg"]
    assert "(prefers-color-scheme: dark) and (prefers-reduced-motion: no-preference)" in sources[0]


def test_needs_block_lists_required_run_and_develop_tools_only() -> None:
    text = (FIXTURES / "needs" / "README.md").read_text(encoding="utf-8")
    assert "Needs: `git`, `uv`" in text
    assert "docker" not in text


def test_needs_line_links_the_needs_page_when_it_exists(tmp_path: Path) -> None:
    root = _copy("needs", tmp_path)
    cfg = config.load(root).masthead
    assert cfg is not None
    assert "[all needs](docs/needs.md)" in masthead.render(root, cfg)
    (root / "docs" / "needs.md").unlink()
    assert "[all needs]" not in masthead.render(root, cfg)


def test_check_fails_on_a_block_made_before_the_needs_page_existed(tmp_path: Path) -> None:
    root = _copy("needs", tmp_path)
    readme = root / "README.md"
    _ = readme.write_text(
        readme.read_text(encoding="utf-8").replace(" · [all needs](docs/needs.md)", ""), encoding="utf-8"
    )
    assert masthead.check(root).status is Status.FAIL


def test_missing_markers_is_unknown(tmp_path: Path) -> None:
    root = _copy("ui", tmp_path)
    _ = (root / "README.md").write_text("# ui\n", encoding="utf-8")
    result = masthead.check(root)
    assert result.status is Status.UNKNOWN
    assert "markers" in result.message


def test_no_masthead_section_is_unknown(tmp_path: Path) -> None:
    root = _copy("ui", tmp_path)
    _ = (root / "dossier.yaml").write_text("schema: 1\nkind: cli\nparts: {}\n", encoding="utf-8")
    assert masthead.check(root).status is Status.UNKNOWN


@pytest.mark.parametrize(
    ("body", "needle"),
    [
        ("logo: x.svg\nbadges: [ci]\n", "need `repo"),
        ("logo: x.svg\nbadges: [version]\n", "needs `registry"),
        ("logo: x.svg\nregistry: gem:x\n", "registry"),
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
    with pytest.raises(config.ConfigError, match=needle):
        _ = config.load(root)


def test_cli_check_and_write_exit_codes(tmp_path: Path) -> None:
    root = _copy("rustlib", tmp_path)
    assert runner.invoke(app, ["masthead", "--root", str(root)]).exit_code == 0
    _ = (root / "dossier.yaml").write_text(
        (root / "dossier.yaml").read_text(encoding="utf-8").replace("A Rust library.", "Changed."),
        encoding="utf-8",
    )
    drift = runner.invoke(app, ["masthead", "--root", str(root)])
    assert drift.exit_code == 1
    assert "dossier masthead --write" in drift.output
    assert runner.invoke(app, ["masthead", "--write", "--root", str(root)]).exit_code == 0
    assert runner.invoke(app, ["masthead", "--root", str(root)]).exit_code == 0
