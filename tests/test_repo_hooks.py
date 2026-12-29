"""The commit hooks of this repo stay fast in a new worktree."""

from pathlib import Path

import yaml

CONFIG = Path(__file__).parents[1] / ".pre-commit-config.yaml"


def test_uv_run_hooks_do_not_build_the_package() -> None:
    config = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    entries = [hook.get("entry", "") for repo in config["repos"] for hook in repo["hooks"]]
    uv_runs = [entry for entry in entries if entry.startswith("uv run ")]
    assert uv_runs
    assert [entry for entry in uv_runs if " --only-group dev " not in entry] == []
