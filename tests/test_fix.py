"""`check --fix` and `--diff`: what is rewritten, what is left alone, and that a second run does nothing."""

import json
import subprocess
from pathlib import Path

import pytest

from cli_helper import run_cli

CHECKS = ("contracts", "claims", "quality", "registry")
START = "<!-- dossier:masthead:start -->"
END = "<!-- dossier:masthead:end -->"
DOSSIER = """\
schema: 1
kind: cli
parts: {}
masthead:
  logo: x.svg
  repo: acme/demo
  uses: [dossier]
generated:
  - {path: README.md, block: cmds, cmd: [cat, cmds.txt]}
  - {path: schema.json, cmd: [cat, fresh.json]}
"""
HOOK = "repos:\n  - repo: https://github.com/evocaslab/dossier\n    hooks: [{id: dossier}]\n"
PROJECT = """\
[project]
name = "demo"
version = "1.0.0"
readme = "README.registry.md"

[project.urls]
Repository = "https://github.com/acme/demo"
"""
README = f"""\
# demo

{START}
{END}

<!-- dossier:cmds:start -->

old commands

<!-- dossier:cmds:end -->

Hand written, [why](WHY.md).
"""
QUALITY = """\
# Quality

<!-- quality-index:start -->
<!-- quality-index:end -->

## QA-1: Quick

```yaml
id: QA-1
attribute: Reliability
status: gap
```
"""


def _put(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_text(text, encoding="utf-8")
    return root


def _repo(root: Path, **over: str) -> Path:
    """Write a repo with one stale derived text per rule, and a stale whole generated file."""
    files = {
        "dossier.yaml": DOSSIER,
        ".pre-commit-config.yaml": HOOK,
        "pyproject.toml": PROJECT,
        "CHANGELOG.md": "# Changelog\n\n## 1.0.0\n",
        "README.md": README,
        "cmds.txt": "demo run\n",
        "fresh.json": "{}\n",
        "schema.json": '{"old": 1}\n',
        "WHY.md": "# Why\n",
        "docs/quality.md": QUALITY,
    }
    return _put(root, files | {k.replace("__", "/"): v for k, v in over.items()})


def _state(root: Path) -> dict[str, tuple[bytes, int]]:
    """Content and inode of every file: a rewrite of the same bytes still shows."""
    found = (p for p in sorted(root.rglob("*")) if p.is_file())
    return {p.relative_to(root).as_posix(): (p.read_bytes(), p.stat().st_ino) for p in found}


def _run(root: Path, *args: str) -> tuple[int, str, str]:
    done = run_cli("check", *args, "--root", str(root))
    return done.exit_code, done.stdout, done.stderr


def _fix(root: Path, *args: str) -> str:
    return _run(root, *args, "--fix")[2]


def test_fix_writes_each_safe_fix_and_leaves_the_rest(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    errors = _fix(root)
    readme = (root / "README.md").read_text(encoding="utf-8")
    assert "<!-- dossier:cmds:start -->\n\ndemo run\n\n<!-- dossier:cmds:end -->" in readme
    assert "![uses dossier]" in readme
    assert "Hand written, [why](WHY.md)." in readme
    assert "| QA-1 | Reliability | Quick |" in (root / "docs/quality.md").read_text(encoding="utf-8")
    copy = (root / "README.registry.md").read_text(encoding="utf-8")
    assert "demo run" in copy
    assert "https://github.com/acme/demo/blob/v1.0.0/WHY.md" in copy
    # a whole generated file is a contract to look at, never rewritten
    assert (root / "schema.json").read_text(encoding="utf-8") == '{"old": 1}\n'
    assert "fixed README.md (contracts, claims)" in errors
    assert "fixed README.registry.md (registry)" in errors


@pytest.mark.parametrize("name", ["claims", "registry"])
def test_the_fixed_checks_pass(name: str, tmp_path: Path) -> None:
    root = _repo(tmp_path)
    _ = _fix(root)
    code, out, _ = _run(root, name)
    assert (code, out.startswith("ok")) == (0, True), out


def test_a_second_run_changes_nothing(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    _ = _fix(root)
    once = _state(root)
    errors = _fix(root)
    assert "fixed" not in errors
    assert _state(root) == once
    assert _run(root, "--diff")[1] == ""


def test_current_files_are_untouched(tmp_path: Path) -> None:
    root = _repo(tmp_path, schema__unused="")
    _ = _fix(root)
    # the good example: hand spacing around the generated parts that every check accepts
    page = root / "docs/quality.md"
    text = page.read_text(encoding="utf-8").replace("-->\n\n| Id", "-->\n\n\n| Id")
    _ = page.write_text(text, encoding="utf-8")
    before = _state(root)
    assert _run(root, "--diff")[1] == ""
    _ = _fix(root)
    assert _state(root) == before


def test_diff_prints_a_patch_that_applies_and_writes_nothing(tmp_path: Path) -> None:
    root = _repo(tmp_path / "repo")
    before = _state(root)
    code, out, errors = _run(root, "--diff")
    assert _state(root) == before
    assert code == 1
    assert "summary:" not in out
    assert "summary:" in errors
    assert "--- /dev/null\n+++ b/README.registry.md" in out
    patch = tmp_path / "fixes.patch"
    _ = patch.write_text(out, encoding="utf-8")
    _ = subprocess.run(["git", "init", "-q"], cwd=root, check=True)  # noqa: S607
    _ = subprocess.run(["git", "apply", str(patch)], cwd=root, check=True)  # noqa: S603, S607
    assert _run(root, "--diff")[1] == ""


def test_skipped_and_unselected_checks_are_never_fixed(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    before = _state(root)
    _ = _fix(root, "links")
    assert _state(root) == before
    _ = _fix(root, "--skip", "contracts", "--skip", "claims", "--skip", "registry")
    after = _state(root)
    assert [name for name in after if after[name] != before.get(name)] == ["docs/quality.md"]


def test_an_unearned_badge_is_never_written(tmp_path: Path) -> None:
    root = _repo(tmp_path, dossier__unused="")
    _ = (root / "dossier.yaml").write_text(DOSSIER.replace("[dossier]", "[ommascore]"), encoding="utf-8")
    _ = _fix(root, "claims")
    assert (root / "README.md").read_text(encoding="utf-8") == README


def test_files_with_cr_line_ends_are_left_alone(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    _ = (root / "README.md").write_bytes(README.replace("\n", "\r\n").encode())
    before = (root / "README.md").read_bytes()
    _ = _fix(root, "contracts")
    assert (root / "README.md").read_bytes() == before


def test_a_link_out_of_the_repo_is_not_written(tmp_path: Path) -> None:
    root = _repo(tmp_path / "repo")
    outside = tmp_path / "outside.md"
    _ = outside.write_text(README, encoding="utf-8")
    (root / "README.md").unlink()
    (root / "README.md").symlink_to(outside)
    _ = _fix(root, "contracts")
    assert outside.read_text(encoding="utf-8") == README


def test_a_link_into_git_is_not_written(tmp_path: Path) -> None:
    root = _repo(tmp_path / "repo")
    hidden = root / ".git" / "config"
    hidden.parent.mkdir(exist_ok=True)
    _ = hidden.write_text(README, encoding="utf-8")
    (root / "README.md").unlink()
    (root / "README.md").symlink_to(hidden)
    _ = _fix(root, "contracts")
    assert hidden.read_text(encoding="utf-8") == README


def test_the_mode_stays(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    (root / "README.md").chmod(0o640)
    _ = _fix(root, "contracts")
    assert (root / "README.md").stat().st_mode & 0o777 == 0o640


def test_fix_leaves_readonly_file_untouched(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    readme = root / "README.md"
    before = readme.read_bytes()
    readme.chmod(0o444)
    try:
        errors = _fix(root, "contracts")
        assert readme.read_bytes() == before
        assert "not fixed README.md" in errors
    finally:
        readme.chmod(0o644)


def test_fix_keeps_json_clean(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    _, out, _ = _run(root, "claims", "--fix", "--json")
    assert json.loads(out)["exit_code"] == 0


def test_fix_and_diff_together_is_refused(tmp_path: Path) -> None:
    code, _, _ = _run(_repo(tmp_path), "--fix", "--diff")
    assert code == 2
