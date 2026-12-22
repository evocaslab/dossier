from pathlib import Path

import pytest
from typer.testing import CliRunner

from dossier import quickstart
from dossier.cli import app
from dossier.model import Status

runner = CliRunner()
MARK = quickstart.MARKER


def _readme(tmp_path: Path, text: str) -> Path:
    _ = (tmp_path / "README.md").write_text(text, encoding="utf-8")
    return tmp_path


def test_marked_block_is_parsed() -> None:
    text = f"# T\n\n{MARK}\n```bash\necho one\necho two\n```\n"
    blocks = quickstart.parse(text)
    assert [b.commands for b in blocks] == [("echo one", "echo two")]
    assert blocks[0].line == 3


def test_unmarked_block_is_never_collected() -> None:
    assert quickstart.parse("```bash\nrm -rf /\n```\n") == []


def test_marker_inside_a_fence_is_documentation_not_a_marker() -> None:
    text = f"```markdown\n{MARK}\n```bash\necho x\n```\n```\n"
    assert quickstart.parse(text) == []


def test_comments_blanks_prompts_and_continuations() -> None:
    text = f"{MARK}\n```sh\n# a comment\n\n$ echo a\necho b \\\n  c\n```\n"
    assert quickstart.parse(text)[0].commands == ("echo a", "echo b c")


def test_blank_line_between_marker_and_fence_is_fine() -> None:
    assert quickstart.parse(f"{MARK}\n\n```bash\ntrue\n```\n")[0].commands == ("true",)


def test_marker_without_a_block_is_an_error() -> None:
    with pytest.raises(quickstart.QuickstartError, match="line 1"):
        _ = quickstart.parse(f"{MARK}\nplain text\n")


def test_non_shell_block_is_an_error() -> None:
    with pytest.raises(quickstart.QuickstartError, match="shell"):
        _ = quickstart.parse(f"{MARK}\n```python\nprint(1)\n```\n")


def test_unclosed_block_is_an_error() -> None:
    with pytest.raises(quickstart.QuickstartError, match="never closed"):
        _ = quickstart.parse(f"{MARK}\n```bash\ntrue\n")


def test_run_ok(tmp_path: Path) -> None:
    root = _readme(tmp_path, f"{MARK}\n```bash\ntouch made\n```\n")
    result = quickstart.run(root)
    assert result.status is Status.OK
    assert (root / "made").exists()


def test_failing_line_fails_and_is_printed(tmp_path: Path) -> None:
    root = _readme(tmp_path, f"{MARK}\n```bash\ntrue\necho boom >&2; exit 3\necho never > after\n```\n")
    result = quickstart.run(root)
    assert result.status is Status.FAIL
    assert "exit 3" in result.message
    assert "echo boom >&2; exit 3" in result.message
    assert "boom" in result.message
    assert not (root / "after").exists()


def test_unmarked_block_is_not_run(tmp_path: Path) -> None:
    root = _readme(tmp_path, f"```bash\ntouch unmarked\n```\n\n{MARK}\n```bash\ntouch marked\n```\n")
    assert quickstart.run(root).status is Status.OK
    assert (root / "marked").exists()
    assert not (root / "unmarked").exists()


def test_no_marked_block_is_unknown(tmp_path: Path) -> None:
    root = _readme(tmp_path, "```bash\ntrue\n```\n")
    assert quickstart.run(root).status is Status.UNKNOWN


def test_missing_readme_is_unknown(tmp_path: Path) -> None:
    assert quickstart.run(tmp_path).status is Status.UNKNOWN


def test_timeout_fails(tmp_path: Path) -> None:
    root = _readme(tmp_path, f"{MARK}\n```bash\nsleep 5\n```\n")
    result = quickstart.run(root, timeout=0.2)
    assert result.status is Status.FAIL
    assert "timed out" in result.message


def test_cli_exit_codes(tmp_path: Path) -> None:
    root = _readme(tmp_path, f"{MARK}\n```bash\nexit 1\n```\n")
    out = runner.invoke(app, ["quickstart", "--root", str(root)])
    assert out.exit_code == 1
    assert "exit 1" in out.output
    _ = (root / "README.md").write_text(f"{MARK}\n```bash\ntrue\n```\n", encoding="utf-8")
    assert runner.invoke(app, ["quickstart", "--root", str(root)]).exit_code == 0
