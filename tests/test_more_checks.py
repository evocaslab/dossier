import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from dossier import __version__, freshness, scaffold
from dossier.checks import CHECKS
from dossier.cli import app
from dossier.model import Status, as_list, as_map, parse_json
from filled import fill_templates

FIXTURES = Path(__file__).parent / "fixtures"
runner = CliRunner()


def _row(value: object) -> dict[str, object]:
    """Return a parsed JSON value that must be an object."""
    mapping = as_map(value)
    assert mapping is not None
    return {str(k): v for k, v in mapping.items()}


def _obj(text: str) -> dict[str, object]:
    """Parse JSON text that must be an object."""
    return _row(parse_json(text))


def _rows(value: object) -> list[dict[str, object]]:
    """Return a parsed JSON list of objects."""
    items = as_list(value)
    assert items is not None
    return [_row(item) for item in items]


@pytest.fixture(autouse=True)
def _pin_today(monkeypatch: pytest.MonkeyPatch) -> None:
    for module in (freshness, scaffold):
        monkeypatch.setattr(module, "today", lambda: dt.date(2026, 11, 25))


def _msg(name: str) -> str:
    return CHECKS[name](FIXTURES / name / "fail").message


def test_decisions_fail_names_each_problem() -> None:
    msg = _msg("decisions")
    assert "differs from the file name" in msg
    assert "status 'maybe'" in msg
    assert "fewer than 2 rows" in msg


def test_stories_fail_names_each_problem() -> None:
    msg = _msg("stories")
    assert "test test_missing not found" in msg
    assert "Index differs" in msg
    assert "US-2 is retired but used again" in msg


def test_stories_bad_gwt_and_two_blocks(tmp_path: Path) -> None:
    page = tmp_path / "docs" / "user-stories.md"
    page.parent.mkdir()
    index = "# S\n\n## Index\n\n| Id | Goal |\n| --- | --- |\n| US-1 | g |\n\n## US-1: g\n\n"
    block = "```yaml\nid: US-1\nactor: a\ngoal: g\nstatus: planned\naccept:\n  - gwt: it works\n```\n\n"
    dup = "```yaml\nid: US-1\n```\n"
    _ = page.write_text(
        f"{index}{block}{dup}",
        encoding="utf-8",
    )
    assert "2 yaml blocks" in CHECKS["stories"](tmp_path).message
    _ = page.write_text(
        page.read_text(encoding="utf-8").split("\n\n```yaml\nid: US-1\n```")[0], encoding="utf-8"
    )
    result = CHECKS["stories"](tmp_path)
    assert result.status is Status.FAIL
    assert "not Given / when / then" in result.message


def _stories_repo(root: Path, test: str, files: dict[str, str]) -> Path:
    page = root / "docs" / "user-stories.md"
    page.parent.mkdir(parents=True)
    head = "# S\n\n## Index\n\n| Id | Goal |\n| --- | --- |\n| US-1 | g |\n\n## US-1: g\n\n"
    block = "```yaml\nid: US-1\nactor: a\ngoal: g\nstatus: built\naccept:\n"
    line = f"  - gwt: Given x, when y, then z.\n    test: {test}\n```\n"
    _ = page.write_text(head + block + line, encoding="utf-8")
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        _ = (root / name).write_text(text, encoding="utf-8")
    return root


_INLINE_RS = "#[cfg(test)]\nmod t {\n    #[sqlx::test]\n    async fn stores_row(pool: Pool) {}\n}\n"


def test_stories_inline_sqlx_test_in_src_passes(tmp_path: Path) -> None:
    root = _stories_repo(tmp_path, "stores_row", {"src/db.rs": _INLINE_RS})
    assert CHECKS["stories"](root).status is Status.OK


@pytest.mark.parametrize("attr", ["#[test]", "#[tokio::test]", '#[tokio::test(flavor = "multi_thread")]'])
def test_stories_rust_test_attributes_count(attr: str, tmp_path: Path) -> None:
    root = _stories_repo(tmp_path, "works", {"src/lib.rs": f"{attr}\nfn works() {{}}\n"})
    assert CHECKS["stories"](root).status is Status.OK


def test_stories_plain_fn_in_src_is_not_a_test(tmp_path: Path) -> None:
    root = _stories_repo(tmp_path, "helper", {"src/lib.rs": "fn helper() {}\n"})
    result = CHECKS["stories"](root)
    assert result.status is Status.FAIL
    assert "test helper not found" in result.message


@pytest.mark.parametrize(
    "head", ["test_01_installs() {", "function test_01_installs {", "function test_01_installs() {"]
)
def test_stories_shell_test_function_counts(head: str, tmp_path: Path) -> None:
    root = _stories_repo(tmp_path, "test_01_installs", {"tests/run.sh": f"{head}\n  :\n}}\n"})
    assert CHECKS["stories"](root).status is Status.OK


def test_stories_shell_function_outside_tests_does_not_count(tmp_path: Path) -> None:
    root = _stories_repo(tmp_path, "helper", {"scripts/run.sh": "helper() {\n  :\n}\n"})
    assert CHECKS["stories"](root).status is Status.FAIL


def test_stories_missing_fn_names_it(tmp_path: Path) -> None:
    root = _stories_repo(tmp_path, "no_such_fn", {"src/db.rs": _INLINE_RS})
    result = CHECKS["stories"](root)
    assert result.status is Status.FAIL
    assert "test no_such_fn not found" in result.message


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("src/a.rs", "#[test]\n#[ignore]\nfn skipped_one() {}\n"),
        ("src/a.rs", '#[sqlx::test]\n#[ignore = "slow"]\nasync fn skipped_one() {}\n'),
        ("tests/test_a.py", "import pytest\n\n@pytest.mark.skip(reason='x')\ndef skipped_one():\n    pass\n"),
        ("tests/a.test.ts", "it.skip('skipped_one', () => {});\n"),
        ("tests/a.test.ts", "it.todo('skipped_one');\n"),
    ],
)
def test_stories_skipped_or_ignored_test_fails_with_name(name: str, text: str, tmp_path: Path) -> None:
    root = _stories_repo(tmp_path, "skipped_one", {name: text})
    result = CHECKS["stories"](root)
    assert result.status is Status.FAIL
    assert "test skipped_one is skipped or ignored" in result.message


def test_freshness_fail_names_age_and_future() -> None:
    msg = _msg("freshness")
    assert "days old" in msg
    assert "in the future" in msg


def test_contracts_fail_names_changelog_and_stale_file() -> None:
    msg = _msg("contracts")
    assert "no '## ' heading for 1.2.4" in msg
    assert "docs/hello.txt: differs" in msg


@pytest.mark.parametrize("name", ["decisions", "stories", "freshness", "contracts", "boundaries"])
def test_empty_repo_is_unknown(name: str, tmp_path: Path) -> None:
    assert CHECKS[name](tmp_path).status is Status.UNKNOWN


def test_missing_tool_is_unknown(tmp_path: Path) -> None:
    boundaries = "schema: 1\nkind: cli\nparts: {}\nboundaries:\n  cmd: [no-such-tool-xyz]\n"
    generated = "generated:\n  - path: a.txt\n    cmd: [no-such-tool-xyz]\n"
    _ = (tmp_path / "dossier.yaml").write_text(f"{boundaries}{generated}", encoding="utf-8")
    assert CHECKS["boundaries"](tmp_path).status is Status.UNKNOWN
    assert CHECKS["contracts"](tmp_path).status is Status.UNKNOWN


@pytest.mark.parametrize("part", sorted(scaffold.PARTS))
def test_new_writes_then_keeps(part: str, tmp_path: Path) -> None:
    first = runner.invoke(app, ["new", part, "--root", str(tmp_path)])
    assert first.exit_code == 0, first.output
    assert first.output.startswith("wrote")
    again = runner.invoke(app, ["new", part, "--root", str(tmp_path)])
    assert again.exit_code == 1
    assert again.output.startswith("exists")
    forced = runner.invoke(app, ["new", part, "--root", str(tmp_path), "--force"])
    assert forced.exit_code == 0


def test_new_reasoning_uses_slug_and_passes(tmp_path: Path) -> None:
    _ = runner.invoke(app, ["new", "reasoning", "--root", str(tmp_path), "--slug", "pick-yaml"])
    assert (tmp_path / "docs" / "decisions" / "D-261125-pick-yaml.md").is_file()
    assert CHECKS["decisions"](tmp_path).status is Status.OK


def test_new_dry_run_writes_nothing_and_json(tmp_path: Path) -> None:
    dry = runner.invoke(app, ["new", "design", "--root", str(tmp_path), "--dry-run", "--json"])
    assert dry.exit_code == 0, dry.output
    data = _obj(dry.output)
    assert data["schema_version"] == 1
    assert data["dry_run"] is True
    assert [f["action"] for f in _rows(data["files"])] == ["would write", "would write"]
    assert not any(tmp_path.iterdir())
    _ = runner.invoke(app, ["new", "design", "--root", str(tmp_path)])
    kept = _obj(runner.invoke(app, ["new", "design", "--root", str(tmp_path), "--json"]).output)
    assert kept["exit_code"] == 1
    assert {f["action"] for f in _rows(kept["files"])} == {"kept"}


def test_agent_help_lists_commands_exit_codes_and_json() -> None:
    result = runner.invoke(app, ["agent-help"])
    assert result.exit_code == 0
    page = result.output
    assert len(page.splitlines()) < 150
    for word in ("dossier check", "dossier new", "EXIT CODES", "schema_version", *CHECKS, *scaffold.PARTS):
        assert word in page


def test_standalone_script_pins_this_version() -> None:
    script = (Path(__file__).parents[1] / "standalone" / "dossier.py").read_text(encoding="utf-8")
    assert f"evocaslab/dossier@v{__version__}" in script


@pytest.mark.parametrize("part", ["identity", "nope"])
def test_new_refuses_untemplated_part(part: str, tmp_path: Path) -> None:
    assert runner.invoke(app, ["new", part, "--root", str(tmp_path)]).exit_code == 2


def test_runs_in_a_bare_temp_repo(tmp_path: Path) -> None:
    """The installed tool, as a subprocess, in a repo with no HQ files: filled templates pass their checks."""
    intro = "# demo\n\nDemo is a small tool that prints a greeting for the user.\n\nStatus: experimental\n\n"
    quick = "## Quick start\n\n```bash\ndemo\n```\n\n"
    links = "[Why](WHY.md) [Design](ARCHITECTURE.md) [Security](SECURITY.md) [Help](CONTRIBUTING.md)\n"
    _ = (tmp_path / "README.md").write_text(f"{intro}{quick}{links}", encoding="utf-8")
    _ = (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "demo"\nversion = "0.3.0"\n', encoding="utf-8"
    )
    tool = [sys.executable, "-m", "dossier"]
    for part in scaffold.PARTS:
        _ = subprocess.run([*tool, "new", part], cwd=tmp_path, check=True, capture_output=True)  # noqa: S603
    fill_templates(tmp_path)
    run = subprocess.run(  # noqa: S603
        [*tool, "check", "--json"], cwd=tmp_path, capture_output=True, text=True, check=False
    )
    data = _obj(run.stdout)
    status = {r["check"]: r["status"] for r in _rows(data["results"])}
    assert status.pop("boundaries") == "unknown"
    # The template dossier.yaml lists only README.md as present, so `reachable` has nothing to reach.
    assert {name for name, state in status.items() if state == "n-a"} == {
        "reachable",
        "quality",
        "drift",
        "claims",
        "registry",
        "features",
        "readme-current",
    }
    assert set(status.values()) == {"ok", "n-a"}, data["results"]
    assert run.returncode == 2


def _block_repo(root: Path, page: str) -> str:
    python = json.dumps(sys.executable)
    head = "schema: 1\nkind: cli\nparts: {}\ngenerated:\n"
    entry = f"  - path: README.md\n    block: list\n    cmd: [{python}, -c, \"print('- a')\"]\n"
    _ = (root / "dossier.yaml").write_text(f"{head}{entry}", encoding="utf-8")
    _ = (root / "README.md").write_text(page, encoding="utf-8")
    _ = (root / "pyproject.toml").write_text('[project]\nversion = "1.0.0"\n', encoding="utf-8")
    _ = (root / "CHANGELOG.md").write_text("## 1.0.0\n", encoding="utf-8")
    return CHECKS["contracts"](root).line()


START = "<!-- dossier:list:start (generated) -->"
END = "<!-- dossier:list:end -->"


def test_generated_block_current_passes(tmp_path: Path) -> None:
    assert _block_repo(tmp_path, f"# t\n\n{START}\n\n- a\n\n{END}\n\ntext\n").startswith("ok")


def test_generated_block_drift_names_file_and_block(tmp_path: Path) -> None:
    line = _block_repo(tmp_path, f"{START}\n- b\n{END}\n")
    assert line.startswith("fail")
    assert "README.md block list: differs" in line


@pytest.mark.parametrize(
    "page", ["- a\n", f"{START}\n- a\n", f"{END}\n- a\n{START}\n", f"text {START}\n- a\n{END}\n"]
)
def test_generated_block_missing_marker_fails(page: str, tmp_path: Path) -> None:
    line = _block_repo(tmp_path, page)
    assert line.startswith("fail")
    assert "README.md block list: needs one" in line


def test_generated_block_name_is_validated(tmp_path: Path) -> None:
    _ = (tmp_path / "dossier.yaml").write_text(
        "schema: 1\nkind: cli\nparts: {}\ngenerated:\n  - {path: a, block: 'A b', cmd: [x]}\n",
        encoding="utf-8",
    )
    assert "`block` must be" in CHECKS["contracts"](tmp_path).message


def test_agent_help_commands_is_a_block_of_usage_lines() -> None:
    result = runner.invoke(app, ["agent-help", "--commands"])
    assert result.exit_code == 0
    lines = result.output.splitlines()
    assert lines[0] == "```text"
    assert lines[-1] == "```"
    assert all(ln.startswith("dossier ") for ln in lines[1:-1])
    assert "dossier --version" in lines
