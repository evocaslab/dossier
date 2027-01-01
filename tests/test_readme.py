import os
import shutil
import subprocess
from pathlib import Path

import pytest

from cli_helper import check_one, run_cli


def _put(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(text, encoding="utf-8")


def _markers(*blocks: str) -> str:
    pairs = [f"<!-- dossier:readme-{b}:start -->\n<!-- dossier:readme-{b}:end -->\n" for b in blocks]
    return "# T\n\nHand-written.\n\n" + "\n".join(pairs)


def _repo(root: Path, *blocks: str, kind: str = "cli") -> None:
    parts = "schema: 1\nkind: " + kind + "\nparts: {}\n"
    _put(root, "dossier.yaml", f"{parts}readme:\n  repo: acme/tool\n  blocks: [{', '.join(blocks)}]\n")
    _put(root, "README.md", _markers(*blocks))


def _written(root: Path) -> str:
    assert run_cli("readme", "--root", str(root)).exit_code == 1
    assert run_cli("readme", "--write", "--root", str(root)).exit_code == 0
    assert run_cli("readme", "--root", str(root)).exit_code == 0
    text = (root / "README.md").read_text(encoding="utf-8")
    assert "Hand-written." in text
    return text


@pytest.mark.parametrize(
    ("kind", "name", "line"),
    [
        ("cli", "pyproject.toml", 'uv tool install "acme-tool @ git+https://github.com/acme/tool@v1.2.3"'),
        ("library", "pyproject.toml", 'uv add "acme-tool @ git+https://github.com/acme/tool@v1.2.3"'),
        ("cli", "Cargo.toml", "cargo install --git https://github.com/acme/tool --tag v1.2.3 acme-tool"),
        (
            "library",
            "Cargo.toml",
            'tool = { package = "acme-tool", git = "https://github.com/acme/tool", tag = "v1.2.3" }',
        ),
    ],
)
def test_install_names_package_and_version(tmp_path: Path, kind: str, name: str, line: str) -> None:
    _repo(tmp_path, "install", kind=kind)
    table = "project" if name == "pyproject.toml" else "package"
    _put(tmp_path, name, f'[{table}]\nname = "acme-tool"\nversion = "1.2.3"\n')
    assert line in _written(tmp_path)


@pytest.mark.parametrize(
    ("members", "installed"),
    [
        ({"tool-core": "", "tool": ""}, "acme/tool --tag v1.2.3 tool"),
        ({"acme-tool-core": "", "acme-tool": ""}, "acme/tool --tag v1.2.3 acme-tool"),
        ({"other": "", "xtask": "publish = false\n"}, "acme/tool --tag v1.2.3 other"),
        ({"one": "", "two": ""}, None),
    ],
)
def test_install_of_a_cargo_workspace_picks_one_member(
    tmp_path: Path, members: dict[str, str], installed: str | None
) -> None:
    _repo(tmp_path, "install")
    workspace = '[workspace]\nmembers = ["crates/*"]\n'
    _put(tmp_path, "Cargo.toml", f'{workspace}[workspace.package]\nversion = "1.2.3"\n')
    for name, extra in members.items():
        _put(tmp_path, f"crates/{name}/Cargo.toml", f'[package]\nname = "{name}"\n{extra}')
    if installed is None:
        assert run_cli("readme", "--root", str(tmp_path)).exit_code == 2
    else:
        assert f"cargo install --git https://github.com/{installed}\n" in _written(tmp_path)


def test_install_of_a_node_library_uses_the_github_tag(tmp_path: Path) -> None:
    _repo(tmp_path, "install", kind="library")
    _put(tmp_path, "package.json", '{"name": "@acme/tool", "version": "1.2.3", "private": true}')
    assert "pnpm add github:acme/tool#v1.2.3" in _written(tmp_path)


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
def test_install_takes_the_release_tag_over_a_dev_version(tmp_path: Path) -> None:
    _repo(tmp_path, "install")
    _put(tmp_path, "Cargo.toml", '[package]\nname = "tool"\nversion = "0.0.0-dev"\n')
    git = shutil.which("git")
    assert git
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    for args in (["init", "-q"], ["add", "."], [*identity, "commit", "-qm", "c"], ["tag", "v0.4.0"]):
        _ = subprocess.run([git, *args], cwd=tmp_path, env=env, check=True)  # noqa: S603
    assert "--tag v0.4.0 tool" in _written(tmp_path)


@pytest.mark.parametrize(
    ("expression", "image"),
    [
        ("MIT OR Apache-2.0", "img.shields.io/badge/license-MIT%20OR%20Apache--2.0-blue"),
        ("MIT", "img.shields.io/github/license/acme/tool"),
    ],
)
def test_a_dual_license_badge_names_both(tmp_path: Path, expression: str, image: str) -> None:
    _repo(tmp_path, "badges")
    _put(tmp_path, "Cargo.toml", f'[workspace.package]\nlicense = "{expression}"\n')
    assert image in _written(tmp_path)


@pytest.mark.parametrize(("heading", "shown"), [("## [1.2.3] - 2026-01-01", True), ("## Unreleased", False)])
def test_the_release_badge_waits_for_a_version_in_the_changelog(
    tmp_path: Path, heading: str, *, shown: bool
) -> None:
    _repo(tmp_path, "badges")
    _put(tmp_path, "CHANGELOG.md", f"# C\n\n{heading}\n")
    assert ("img.shields.io/github/v/tag/acme/tool" in _written(tmp_path)) is shown


def test_the_license_badge_links_the_file_that_exists(tmp_path: Path) -> None:
    _repo(tmp_path, "badges")
    _put(tmp_path, "LICENSE.txt", "ISC\n")
    assert "blob/HEAD/LICENSE.txt)" in _written(tmp_path)


def test_cargo_install_is_locked_with_a_lock_file(tmp_path: Path) -> None:
    _repo(tmp_path, "install")
    _put(tmp_path, "Cargo.toml", '[package]\nname = "tool"\nversion = "1.2.3"\n')
    _put(tmp_path, "Cargo.lock", "")
    assert "cargo install --locked --git" in _written(tmp_path)


def test_the_ci_badge_follows_check_yml_too(tmp_path: Path) -> None:
    _repo(tmp_path, "badges")
    _put(tmp_path, ".github/workflows/check.yml", "on: push\n")
    assert "actions/workflows/check.yml/badge.svg" in _written(tmp_path)


def test_badges_and_docs_follow_the_files(tmp_path: Path) -> None:
    _repo(tmp_path, "badges", "docs")
    _put(tmp_path, ".github/workflows/ci.yml", "on: push\n")
    _put(tmp_path, "pyproject.toml", '[project]\nname = "a"\nrequires-python = ">=3.12"\n')
    _put(tmp_path, "CHANGELOG.md", "# C\n")
    text = _written(tmp_path)
    assert "actions/workflows/ci.yml/badge.svg" in text
    assert "python-3.12%2B-blue" in text
    assert "- [Changelog](CHANGELOG.md)" in text
    assert "SECURITY.md" not in text
    assert "Scorecard" not in text


@pytest.mark.skipif(shutil.which("just") is None, reason="just is not installed")
def test_commands_lists_documented_public_recipes(tmp_path: Path) -> None:
    _repo(tmp_path, "commands")
    _put(tmp_path, "justfile", "# Run a | b.\nq-test:\n    true\n\n# Hidden.\n[private]\nx:\n    true\n")
    text = _written(tmp_path)
    assert "| `just q-test` | Run a \\| b. |" in text
    assert "Hidden" not in text


STORY = "## US-{n}: g\n\n```yaml\nid: US-{n}\nstatus: {status}\n```\n"


def _features(root: Path, *entries: str) -> None:
    _put(
        root, "docs/user-stories.md", STORY.format(n=1, status="built") + STORY.format(n=2, status="partial")
    )
    _put(root, "docs/features.yaml", "schema: 1\nfeatures:\n" + "".join(f"  - {e}\n" for e in entries))


def test_features_block_shows_only_public_built_features(tmp_path: Path) -> None:
    _repo(tmp_path, "features")
    _features(
        tmp_path,
        "{id: f.shown, name: Shown, summary: Yes., status: built, public: true, usecases: [US-1, uc.a]}",
        "{id: f.nokey, name: NoKey, summary: No., status: built}",
        "{id: f.plan, name: Plan, summary: No., status: planned, public: true}",
        "{id: f.over, name: Over, summary: No., status: built, public: true, usecases: [US-2]}",
    )
    text = _written(tmp_path)
    assert "- **Shown**: Yes." in text
    assert "NoKey" not in text
    assert "Plan" not in text
    assert "Over" not in text
    status, msg, _ = check_one("features", tmp_path)
    assert status == "fail", msg
    assert "f.over: built, but story US-2 is partial" in msg


@pytest.mark.parametrize(
    ("entry", "problem"),
    [
        ("{id: Bad, name: n, summary: s, status: built}", "id must look like"),
        ("{id: f.a, summary: s, status: built}", "`name` must be"),
        ("{id: f.a, name: n, summary: s, status: done}", "`status` must be"),
        ('{id: f.a, name: n, summary: s, status: built, public: "yes"}', "`public` must be"),
        ("{id: f.a, name: n, summary: s, status: built, usecases: [US-9]}", "story US-9 is not in"),
    ],
)
def test_features_rejects(tmp_path: Path, entry: str, problem: str) -> None:
    _features(tmp_path, entry)
    status, msg, _ = check_one("features", tmp_path)
    assert status == "fail", msg
    assert problem in msg


def test_missing_markers_fail_and_missing_facts_are_unknown(tmp_path: Path) -> None:
    _repo(tmp_path, "install")
    assert run_cli("readme", "--root", str(tmp_path)).exit_code == 2
    _put(tmp_path, "pyproject.toml", '[project]\nname = "a"\nversion = "1.0.0"\n')
    _put(tmp_path, "README.md", "# T\n")
    assert run_cli("readme", "--root", str(tmp_path)).exit_code == 1


def test_a_block_that_would_hold_its_own_marker_is_refused(tmp_path: Path) -> None:
    _repo(tmp_path, "features")
    _features(
        tmp_path,
        "{id: f.m, name: M, summary: '<!-- dossier:readme-features:end -->', status: built, public: true}",
    )
    before = (tmp_path / "README.md").read_text(encoding="utf-8")

    result = run_cli("readme", "--write", "--root", str(tmp_path))

    assert result.exit_code == 1, result.output
    assert "would hold its own marker" in result.output
    assert (tmp_path / "README.md").read_text(encoding="utf-8") == before


def test_without_the_section_nothing_applies(tmp_path: Path) -> None:
    assert check_one("readme-current", tmp_path)[0] == "n-a"
    assert check_one("features", tmp_path)[0] == "n-a"


def test_fix_and_command_write_the_blocks(tmp_path: Path) -> None:
    _repo(tmp_path, "docs")
    _put(tmp_path, "SECURITY.md", "# S\n")
    assert run_cli("readme", "--root", str(tmp_path)).exit_code == 1
    assert "README.md" in run_cli("check", "readme-current", "--diff", "--root", str(tmp_path)).stdout
    assert run_cli("readme", "--root", str(tmp_path), "--write").exit_code == 0
    assert run_cli("check", "readme-current", "--diff", "--root", str(tmp_path)).stdout == ""


def test_write_stays_inside_the_repo(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    _repo(root, "docs")
    _put(root, "SECURITY.md", "# S\n")
    outside = tmp_path / "outside.md"
    _ = outside.write_text(_markers("docs"), encoding="utf-8")
    (root / "README.md").unlink()
    (root / "README.md").symlink_to(outside)
    assert run_cli("readme", "--write", "--root", str(root)).exit_code != 0
    assert "Security" not in outside.read_text(encoding="utf-8")
