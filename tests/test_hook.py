"""The published prek hook passes in a repo whose dossier is complete, and `--skip` behaves."""

from pathlib import Path
from typing import cast

import pytest
import yaml

from cli_helper import run_cli
from filled import fill_templates

REPO = Path(__file__).resolve().parent.parent

README = """# Demo

Demo is a small command line tool.

Status: experimental

## Install

```bash
uv tool install demo
```

## Usage

```bash
demo --help
```
"""


def _complete_repo(root: Path) -> None:
    for part in ("purpose", "reasoning", "design", "contract", "trust", "help", "agents"):
        assert run_cli("new", part, "--root", str(root)).exit_code == 0, part
    fill_templates(root)
    present = {
        "purpose": "WHY.md",
        "reasoning": "docs/decisions",
        "design": "ARCHITECTURE.md",
        "contract": "CHANGELOG.md",
        "trust": "SECURITY.md",
        "help": "CONTRIBUTING.md",
        "agents": "AGENTS.md",
    }
    parts = "".join(f"  {part}:\n    present: [{path}]\n" for part, path in present.items())
    links = "".join(f"- [{path}]({path})\n" for path in (*present.values(), "docs/user-stories.md"))
    files = {
        "dossier.yaml": f"schema: 1\nkind: cli\nparts:\n{parts}  identity:\n    exempt: demo\n",
        "README.md": f"{README}\n## Read on\n\n{links}",
        "pyproject.toml": '[project]\nname = "demo"\nversion = "0.1.0"\n',
        "CHANGELOG.md": "# Changelog\n\n## 0.1.0 - 2026-01-01\n\n- First.\n",
    }
    for name, text in files.items():
        _ = (root / name).write_text(text, encoding="utf-8")


def _hook_argv() -> list[str]:
    hooks = cast(
        "list[object]", yaml.safe_load((REPO / ".pre-commit-hooks.yaml").read_text(encoding="utf-8"))
    )
    assert isinstance(hooks, list)
    assert isinstance(hooks[0], dict)
    hook = cast("dict[str, object]", hooks[0])
    program, *command = str(hook["entry"]).split()
    assert program == "dossier"
    args = cast("list[object]", hook["args"])
    assert isinstance(args, list)
    return [*command, *(str(arg) for arg in args)]


def test_hook_passes_a_complete_repo_without_the_project_tools(tmp_path: Path) -> None:
    _complete_repo(tmp_path)
    result = run_cli(*_hook_argv(), "--root", str(tmp_path))
    assert result.exit_code == 0, result.output
    assert "skip    boundaries: not run (--skip)" in result.output


def test_without_the_skip_the_same_repo_is_unknown(tmp_path: Path) -> None:
    _complete_repo(tmp_path)
    result = run_cli("check", "--root", str(tmp_path))
    assert result.exit_code == 2, result.output


@pytest.mark.parametrize("argv", [["--skip", "nope"], ["links", "--skip", "links"]])
def test_bad_skip_is_a_usage_error(argv: list[str]) -> None:
    assert run_cli("check", *argv).exit_code == 2
