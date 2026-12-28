"""`contracts` takes the version from the release tag when `dossier.yaml` says `version: tag`."""

import shutil
import subprocess
from pathlib import Path

import pytest

from cli_helper import check_one


def _git(root: Path, *args: str) -> None:
    who = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    exe = shutil.which("git")
    assert exe is not None
    _ = subprocess.run(  # noqa: S603 - fixed git argv in test temp repo
        [exe, *who, "-c", "tag.gpgsign=false", *args], cwd=root, check=True, capture_output=True
    )


def _repo(root: Path, *, version: str = "tag", log: str = "## 0.10.0 - 2026-01-01\n") -> None:
    config = f"schema: 1\nkind: library\nversion: {version}\nparts: {{}}\n"
    _ = (root / "dossier.yaml").write_text(config, encoding="utf-8")
    _ = (root / "CHANGELOG.md").write_text(log, encoding="utf-8")
    _git(root, "init", "-q", "-b", "main")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")


@pytest.fixture(autouse=True)
def _no_hook_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)


def test_highest_release_tag_merged_into_head_is_the_version(tmp_path: Path) -> None:
    _repo(tmp_path)
    for tag in ("v0.9.0", "v0.10.0", "v2.0.0-rc.1", "nightly"):
        _git(tmp_path, "tag", tag)
    _git(tmp_path, "switch", "-qc", "side")
    _git(tmp_path, "commit", "-qm", "side", "--allow-empty")
    _git(tmp_path, "tag", "v9.0.0")
    _git(tmp_path, "switch", "-q", "main")
    status, msg, _ = check_one("contracts", tmp_path)
    assert status == "ok", msg
    _ = (tmp_path / "CHANGELOG.md").write_text("## 0.9.0\n## 2.0.0-rc.1\n## 9.0.0\n", encoding="utf-8")
    status, msg, _ = check_one("contracts", tmp_path)
    assert status == "fail", msg
    assert "0.10.0" in msg
    assert "git tag v0.10.0" in msg


def test_a_release_tag_without_a_heading_fails(tmp_path: Path) -> None:
    _repo(tmp_path, log="## Unreleased\n")
    _git(tmp_path, "tag", "1.2.3")
    status, msg, _ = check_one("contracts", tmp_path)
    assert status == "fail", msg
    assert "git tag 1.2.3" in msg


def test_no_tag_is_unknown_even_with_a_manifest(tmp_path: Path) -> None:
    _ = (tmp_path / "package.json").write_text('{"version": "0.10.0"}', encoding="utf-8")
    _repo(tmp_path)
    status, msg, _ = check_one("contracts", tmp_path)
    assert status == "unknown", msg
    assert "no vX.Y.Z tag" in msg


def test_another_version_value_is_refused(tmp_path: Path) -> None:
    _repo(tmp_path, version="git")
    status, msg, _ = check_one("contracts", tmp_path)
    assert status == "fail", msg
    assert "version must be tag" in msg
