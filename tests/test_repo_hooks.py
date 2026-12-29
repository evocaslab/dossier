"""The commit hooks of this repo stay fast in a new worktree."""

from pathlib import Path

CONFIG = Path(__file__).parents[1] / ".pre-commit-config.yaml"


def test_uv_run_hooks_do_not_build_the_package() -> None:
    lines = [line.strip() for line in CONFIG.read_text(encoding="utf-8").splitlines()]
    uv_runs = [line for line in lines if line.startswith("entry: uv run ")]
    assert uv_runs
    assert [line for line in uv_runs if " --only-group dev " not in line] == []
