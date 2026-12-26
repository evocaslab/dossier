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
        encoding="utf-8",
        errors="surrogateescape",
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


def test_drift_reads_the_history_once_for_all_pages(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _init_repo(tmp_path)
    _ = _commit(repo, {f"src/{n}.py": "0\n" for n in "abc"}, "code")
    for n in "abc":
        _ = _commit(repo, {f"docs/{n}.md": f"# P\n\n<!-- rests_on: src/{n}.py -->\n"}, f"page {n}")
        _ = _commit(repo, {f"src/{n}.py": "1\n"}, f"change {n}")
    newest = _commit(repo, {"src/a.py": "2\n"}, "change a again")

    trace = tmp_path / "trace.txt"
    monkeypatch.setenv("GIT_TRACE", str(trace))
    result = drift.check(repo)
    reads = [ln for ln in trace.read_text(encoding="utf-8").splitlines() if "--name-only" in ln]
    assert len(reads) == 1
    assert f"docs/a.md: 2 commit(s) (newest {newest} change a again)" in result.message
    assert "docs/b.md: 1 commit(s)" in result.message
    assert "docs/c.md: 1 commit(s)" in result.message


def test_drift_counts_a_side_branch_merged_after_the_page(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    page = "# Arch\n\n<!-- rests_on: src/ -->\n"
    _ = _commit(repo, {"ARCHITECTURE.md": page, "src/a.py": "1\n"}, "init")
    _ = _git(repo, "checkout", "-q", "-b", "side")
    side = _commit(repo, {"src/b.py": "1\n"}, "side change")
    _ = _git(repo, "checkout", "-q", "main")
    _ = _commit(repo, {"ARCHITECTURE.md": page + "\nMore.\n"}, "page again")
    _ = _git(repo, "merge", "-q", "--no-ff", "-m", "merge side", "side")

    result = drift.check(repo)
    assert f"ARCHITECTURE.md: 1 commit(s) (newest {side} side change)" in result.message


def test_drift_sees_a_file_moved_out_and_a_non_ascii_path(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    accented = "src/caf\u00e9.txt"
    _ = _commit(
        repo,
        {
            "docs/moved.md": "# M\n\n<!-- rests_on: src/a.py -->\n",
            "docs/name.md": "# N\n\n<!-- rests_on: src/*.txt -->\n",
            "src/a.py": "one\ntwo\nthree\n",
            accented: "1\n",
        },
        "init",
    )
    (repo / "lib").mkdir()
    _ = _git(repo, "mv", "src/a.py", "lib/a.py")
    _ = _git(repo, "commit", "-m", "move a")
    _ = _commit(repo, {accented: "2\n"}, "change text")

    message = drift.check(repo).message
    assert "docs/moved.md: 1 commit(s)" in message
    assert "docs/name.md: 1 commit(s)" in message


@pytest.mark.parametrize("name", ["caf\udce9.py", "two\nlines.py"])
def test_drift_counts_a_path_with_an_odd_name(tmp_path: Path, name: str) -> None:
    repo = _init_repo(tmp_path)
    page = "# Arch\n\n<!-- rests_on: src/ -->\n"
    _ = _commit(repo, {"ARCHITECTURE.md": page, "src/a.py": "1\n"}, "init")
    blob = _git(repo, "rev-parse", "HEAD:src/a.py")
    # Through the index: not every file system can hold such a name.
    _ = _git(repo, "update-index", "--add", "--cacheinfo", f"100644,{blob},src/{name}")
    _ = _git(repo, "commit", "-m", "odd name")

    assert "ARCHITECTURE.md: 1 commit(s)" in drift.check(repo).message


@pytest.mark.parametrize("subject", ["odd \x1e subject", "odd\x1e0\t0\tx", "", "src/a.py"])
def test_drift_takes_any_commit_subject(tmp_path: Path, subject: str) -> None:
    repo = _init_repo(tmp_path)
    page = "# Arch\n\n<!-- rests_on: src/ -->\n"
    _ = _commit(repo, {"ARCHITECTURE.md": page, "src/a.py": "1\n"}, "init")
    _ = (repo / "src/a.py").write_text("2\n", encoding="utf-8")
    _ = _git(repo, "commit", "-a", "--allow-empty-message", "-m", subject)
    _ = _commit(repo, {"notes.txt": "1\n"}, "unrelated")
    newest = _commit(repo, {"src/b.py": "1\n", "src/c.py": "1\n"}, "last")

    assert f"ARCHITECTURE.md: 2 commit(s) (newest {newest} last)" in drift.check(repo).message


def test_drift_shows_a_subject_that_is_not_utf_8(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    page = "# Arch\n\n<!-- rests_on: src/ -->\n"
    _ = _commit(repo, {"ARCHITECTURE.md": page, "src/a.py": "1\n"}, "init")
    # Git recodes a message it takes for UTF-8; one in an encoding it does not know stays as it is.
    _ = _git(repo, "config", "i18n.commitEncoding", "x-unknown")
    _ = _commit(repo, {"src/a.py": "2\n"}, "caf\udce9")

    result = runner.invoke(app, ["check", "drift", "--root", str(repo)])
    assert result.exit_code == 0
    assert "caf\ufffd" in result.stdout


def test_drift_in_a_subfolder_of_the_repo(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    page = "# Arch\n\n<!-- rests_on: src/**/*.py -->\n"
    _ = _commit(repo, {"pkg/ARCHITECTURE.md": page, "pkg/src/a.py": "1\n", "src/a.py": "1\n"}, "init")
    _ = _commit(repo, {"src/a.py": "2\n"}, "outside")
    newest = _commit(repo, {"pkg/src/a.py": "2\n"}, "inside")

    assert f"1 commit(s) (newest {newest} inside)" in drift.check(repo / "pkg").message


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
