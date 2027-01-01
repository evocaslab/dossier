from pathlib import Path

from cli_helper import run_cli

MARK = "<!-- dossier:run -->"


def _readme(tmp_path: Path, text: str) -> Path:
    _ = (tmp_path / "README.md").write_text(text, encoding="utf-8")
    return tmp_path


def test_run_ok(tmp_path: Path) -> None:
    root = _readme(tmp_path, f"{MARK}\n```bash\ntouch made\n```\n")
    res = run_cli("quickstart", "--root", str(root))
    assert res.exit_code == 0, res.output
    assert (root / "made").exists()


def test_failing_line_fails_and_is_printed(tmp_path: Path) -> None:
    root = _readme(tmp_path, f"{MARK}\n```bash\ntrue\necho boom >&2; exit 3\necho never > after\n```\n")
    res = run_cli("quickstart", "--root", str(root))
    assert res.exit_code == 1, res.output
    assert "exit 3" in res.output
    assert "echo boom >&2; exit 3" in res.output
    assert "boom" in res.output
    assert not (root / "after").exists()


def test_unmarked_block_is_not_run(tmp_path: Path) -> None:
    root = _readme(tmp_path, f"```bash\ntouch unmarked\n```\n\n{MARK}\n```bash\ntouch marked\n```\n")
    assert run_cli("quickstart", "--root", str(root)).exit_code == 0
    assert (root / "marked").exists()
    assert not (root / "unmarked").exists()


def test_no_marked_block_is_unknown(tmp_path: Path) -> None:
    root = _readme(tmp_path, "```bash\ntrue\n```\n")
    assert run_cli("quickstart", "--root", str(root)).exit_code == 2


def test_missing_readme_is_unknown(tmp_path: Path) -> None:
    assert run_cli("quickstart", "--root", str(tmp_path)).exit_code == 2


def test_non_utf8_readme_is_unknown(tmp_path: Path) -> None:
    _ = (tmp_path / "README.md").write_bytes(b"\xff")
    res = run_cli("quickstart", "--root", str(tmp_path))
    assert res.exit_code == 2, res.output
    assert "cannot read README.md" in res.output


def test_missing_bash_is_unknown(tmp_path: Path) -> None:
    root = _readme(tmp_path, f"{MARK}\n```bash\ntrue\n```\n")
    empty = tmp_path / "bin"
    empty.mkdir()
    res = run_cli("quickstart", "--root", str(root), env={"PATH": str(empty)})
    assert res.exit_code == 2, res.output
    assert "unknown quickstart:" in res.output


def test_cli_exit_codes(tmp_path: Path) -> None:
    root = _readme(tmp_path, f"{MARK}\n```bash\nexit 1\n```\n")
    out = run_cli("quickstart", "--root", str(root))
    assert out.exit_code == 1
    assert "exit 1" in out.output
    _ = (root / "README.md").write_text(f"{MARK}\n```bash\ntrue\n```\n", encoding="utf-8")
    assert run_cli("quickstart", "--root", str(root)).exit_code == 0
