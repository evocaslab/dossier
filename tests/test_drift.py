import json
import shutil
import subprocess
from pathlib import Path
from typing import cast

import pytest
from typer.testing import CliRunner

from dossier import config, drift
from dossier.cli import app
from dossier.model import Status

runner = CliRunner()


def _git(repo: Path, *args: str) -> str:
    exe = shutil.which("git")
    assert exe is not None
    run = subprocess.run(  # noqa: S603 - fixed git argv in test temp repo
        [exe, *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return run.stdout.strip()


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _ = _git(repo, "init", "-b", "main")
    _ = _git(repo, "config", "user.email", "test@example.com")
    _ = _git(repo, "config", "user.name", "Test")
    return repo


def _commit(repo: Path, files: dict[str, str], message: str) -> str:
    for name, content in files.items():
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        _ = target.write_text(content, encoding="utf-8")
    _ = _git(repo, "add", ".")
    _ = _git(repo, "commit", "-m", message)
    return _git(repo, "rev-parse", "--short", "HEAD")


def test_parse_rests_on_front_matter_and_comment_skips_fences() -> None:
    text = (
        "---\n"
        "rests_on:\n"
        "  - src/a.py\n"
        "  - src/**/*.py\n"
        "---\n"
        "# Arch\n"
        "<!-- rests_on: pyproject.toml, src/a.py -->\n"
        "```markdown\n"
        "<!-- rests_on: ignored.py -->\n"
        "```\n"
    )
    assert drift.parse_rests_on(text) == ("src/a.py", "src/**/*.py", "pyproject.toml")


def test_parse_rests_on_single_string_and_absent() -> None:
    assert drift.parse_rests_on("---\nrests_on: src/app.py\n---\n# A\n") == ("src/app.py",)
    assert drift.parse_rests_on("# No declaration here\n") == ()


@pytest.mark.parametrize(
    ("path", "pattern", "expected"),
    [
        ("src/a.py", "src/**/*.py", True),
        ("src/pkg/sub/a.py", "src/**/*.py", True),
        ("src/a.py", "src/*.py", True),
        ("src/pkg/a.py", "src/*.py", False),
        ("src/pkg/a.py", "src/", True),
        ("./src/a.py", "src/a.py", True),
        ("other/a.py", "src/**", False),
    ],
)
def test_matches_glob(path: str, pattern: str, *, expected: bool) -> None:
    assert drift.matches_glob(path, pattern) is expected


def test_drift_hit_warns_by_default_with_count_and_newest_commit(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _ = _commit(
        repo,
        {
            "ARCHITECTURE.md": "# Arch\n\n<!-- rests_on: src/**/*.py -->\n",
            "src/core.py": "x = 1\n",
        },
        "initial arch",
    )
    _ = _commit(repo, {"src/core.py": "x = 2\n"}, "first core change")
    _ = _commit(repo, {"notes.txt": "unrelated\n"}, "unrelated note")
    newest = _commit(repo, {"src/pkg/helper.py": "y = 3\n"}, "add helper")

    result = drift.check(repo)
    assert result.status is Status.OK
    assert "warning:" in result.message
    assert "ARCHITECTURE.md: 2 commit(s)" in result.message
    assert f"newest {newest} add helper" in result.message


def test_drift_hit_fails_above_threshold_and_emits_finding(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _ = _commit(
        repo,
        {
            "dossier.yaml": "schema: 1\nkind: cli\nparts: {}\ndrift:\n  max_commits: 1\n",
            "ARCHITECTURE.md": "---\nrests_on:\n  - src/*.py\n---\n# Arch\n",
            "src/app.py": "v = 1\n",
        },
        "init",
    )
    _ = _commit(repo, {"src/app.py": "v = 2\n"}, "bump 2")
    newest = _commit(repo, {"src/app.py": "v = 3\n"}, "bump 3")

    cli_res = runner.invoke(app, ["check", "drift", "--root", str(repo), "--format", "check-result"])
    assert cli_res.exit_code == 1
    record = cast("dict[str, object]", json.loads(cli_res.stdout.strip()))
    assert record["check"] == "drift.drift"
    assert record["part"] == {"kind": "file", "id": "ARCHITECTURE.md"}
    evidence = str(record["evidence"])
    assert "2 commit(s)" in evidence
    assert newest in evidence


def test_drift_miss_when_only_unrelated_files_change(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _ = _commit(
        repo,
        {
            "ARCHITECTURE.md": "# Arch\n\n<!-- rests_on: src/core.py -->\n",
            "src/core.py": "x = 1\n",
        },
        "init",
    )
    _ = _commit(repo, {"src/other.py": "y = 1\n"}, "touch other file")

    result = drift.check(repo)
    assert result.status is Status.OK
    assert "warning:" not in result.message
    assert "no drift" in result.message


def test_drift_page_without_rests_on_is_skipped(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _ = _commit(repo, {"ARCHITECTURE.md": "# Arch\n", "src/core.py": "x = 1\n"}, "init")
    _ = _commit(repo, {"src/core.py": "x = 2\n"}, "change")

    result = drift.check(repo)
    assert result.status is Status.NOT_APPLICABLE
    assert result.message == "no pages declare rests_on:"


def test_drift_commits_after_shared_matcher(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _ = _commit(
        repo,
        {
            "docs/decisions/D-261124-example.md": "---\nrests_on: [src/a.py]\n---\n# D\n",
            "src/a.py": "1\n",
        },
        "add decision",
    )
    newest = _commit(repo, {"src/a.py": "2\n"}, "change a")
    page = repo / "docs/decisions/D-261124-example.md"
    info = drift.commits_after(repo, page, drift.parse_rests_on(page.read_text(encoding="utf-8")))
    assert info is not None
    assert info.count == 1
    assert info.newest_sha == newest
    assert info.newest_subject == "change a"


def test_drift_not_a_git_repo_is_unknown(tmp_path: Path) -> None:
    _ = (tmp_path / "ARCHITECTURE.md").write_text("# Arch\n<!-- rests_on: src/ -->\n", encoding="utf-8")
    result = drift.check(tmp_path)
    assert result.status is Status.UNKNOWN


@pytest.mark.parametrize(
    "raw", ["drift: bad\n", "drift:\n  max_commits: -1\n", "drift:\n  max_commits: true\n"]
)
def test_bad_drift_config_raises(tmp_path: Path, raw: str) -> None:
    _ = (tmp_path / "dossier.yaml").write_text(f"schema: 1\nkind: cli\nparts: {{}}\n{raw}", encoding="utf-8")
    with pytest.raises(config.ConfigError, match="drift"):
        _ = config.load(tmp_path)
