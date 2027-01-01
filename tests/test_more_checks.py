import datetime as dt
import json
import sys
from pathlib import Path

import pytest

from cli_helper import CHECKS, PARTS, __version__, as_list, as_map, check_one, parse_json, run_cli
from filled import fill_templates

FIXTURES = Path(__file__).parent / "fixtures"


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


def _msg(name: str) -> str:
    return check_one(name, FIXTURES / name / "fail")[1]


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
    assert "2 yaml blocks" in check_one("stories", tmp_path)[1]
    _ = page.write_text(
        page.read_text(encoding="utf-8").split("\n\n```yaml\nid: US-1\n```")[0], encoding="utf-8"
    )
    status, msg, _ = check_one("stories", tmp_path)
    assert status == "fail", msg
    assert "not Given / when / then" in msg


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
    assert check_one("stories", root)[0] == "ok"


@pytest.mark.parametrize("attr", ["#[test]", "#[tokio::test]", '#[tokio::test(flavor = "multi_thread")]'])
def test_stories_rust_test_attributes_count(attr: str, tmp_path: Path) -> None:
    root = _stories_repo(tmp_path, "works", {"src/lib.rs": f"{attr}\nfn works() {{}}\n"})
    assert check_one("stories", root)[0] == "ok"


def test_stories_plain_fn_in_src_is_not_a_test(tmp_path: Path) -> None:
    root = _stories_repo(tmp_path, "helper", {"src/lib.rs": "fn helper() {}\n"})
    status, msg, _ = check_one("stories", root)
    assert status == "fail", msg
    assert "test helper not found" in msg


def test_stories_test_in_tests_rs_counts(tmp_path: Path) -> None:
    root = _stories_repo(tmp_path, "from_tests_rs", {"src/tests.rs": "#[test]\nfn from_tests_rs() {}\n"})
    assert check_one("stories", root)[0] == "ok"


@pytest.mark.parametrize(
    "head", ["test_01_installs() {", "function test_01_installs {", "function test_01_installs() {"]
)
def test_stories_shell_test_function_counts(head: str, tmp_path: Path) -> None:
    root = _stories_repo(tmp_path, "test_01_installs", {"tests/run.sh": f"{head}\n  :\n}}\n"})
    assert check_one("stories", root)[0] == "ok"


def test_stories_shell_function_outside_tests_does_not_count(tmp_path: Path) -> None:
    root = _stories_repo(tmp_path, "helper", {"scripts/run.sh": "helper() {\n  :\n}\n"})
    assert check_one("stories", root)[0] == "fail"


def test_stories_missing_fn_names_it(tmp_path: Path) -> None:
    root = _stories_repo(tmp_path, "no_such_fn", {"src/db.rs": _INLINE_RS})
    status, msg, _ = check_one("stories", root)
    assert status == "fail", msg
    assert "test no_such_fn not found" in msg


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
    status, msg, _ = check_one("stories", root)
    assert status == "fail", msg
    assert "test skipped_one is skipped or ignored" in msg


def test_stories_unknown_key_and_wrong_type_name_position(tmp_path: Path) -> None:
    page = tmp_path / "docs" / "user-stories.md"
    page.parent.mkdir(parents=True)
    head = "# S\n\n## Index\n\n| Id | Goal |\n| --- | --- |\n| US-1 | g |\n\n## US-1: g\n\n"
    _ = page.write_text(
        head
        + "  ```yaml\n  schema: 1\n  id: US-1\n  actor: user\n  goal: g\n  status: planned\n  extra: 1\n"
        + "  accept:\n    - gwt: Given a, when b, then c.\n  ```\n",
        encoding="utf-8",
    )
    status, msg, _ = check_one("stories", tmp_path)
    assert status == "fail", msg
    assert "docs/user-stories.md:17:3" in msg

    _ = page.write_text(
        head
        + '```yaml\nschema: "1"\nid: US-1\nactor: user\ngoal: g\nstatus: planned\n'
        + "accept:\n  - gwt: Given a, when b, then c.\n```\n",
        encoding="utf-8",
    )
    status, msg, _ = check_one("stories", tmp_path)
    assert status == "fail", msg
    assert "docs/user-stories.md:12:9" in msg


def test_stories_results_cli_formats_and_usage(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    tests_dir = tmp_path / "tests"
    docs.mkdir()
    tests_dir.mkdir()
    _ = (docs / "user-stories.md").write_text(
        """# Stories

## Index

| Id | Goal |
| --- | --- |
| US-1 | g |

## US-1: g

```yaml
schema: 1
id: US-1
actor: user
goal: g
status: built
accept:
  - gwt: Given a, when b, then c.
    test: test_a
  - gwt: Given d, when e, then f.
    test: test_b
  - gwt: Given g, when h, then i.
    test: test_c
```
""",
        encoding="utf-8",
    )
    _ = (tests_dir / "test_x.py").write_text(
        "def test_a(): pass\ndef test_b(): pass\ndef test_c(): pass\n",
        encoding="utf-8",
    )
    _ = (docs / "features.yaml").write_text(
        """schema: 1
features:
  - id: f.pub
    name: Pub
    summary: S
    status: built
    public: true
    usecases: [US-1]
""",
        encoding="utf-8",
    )
    junit = tmp_path / "junit.xml"
    _ = junit.write_text(
        """<testsuites>
  <testsuite name="p">
    <testcase name="test_a"/>
    <testcase name="test_b"><skipped/></testcase>
  </testsuite>
</testsuites>""",
        encoding="utf-8",
    )

    res_json = run_cli("check", "stories", "--root", str(tmp_path), "--results", str(junit), "--json")
    assert res_json.exit_code == 1
    assert "1 of 3" in res_json.stdout
    assert "test_b: skipped" in res_json.stdout
    assert "test_c: absent" in res_json.stdout

    res_cr = run_cli(
        "check", "stories", "--root", str(tmp_path), "--results", str(junit), "--format", "check-result"
    )
    assert res_cr.exit_code == 1
    assert "stories.test-results" in res_cr.stdout

    bad_usage = run_cli("check", "links", "--root", str(tmp_path), "--results", str(junit))
    assert bad_usage.exit_code == 2

    no_check = run_cli("check", "--root", str(tmp_path), "--results", str(junit))
    assert no_check.exit_code == 2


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
    assert check_one(name, tmp_path)[0] == "unknown"


def test_missing_tool_is_unknown(tmp_path: Path) -> None:
    boundaries = "schema: 1\nkind: cli\nparts: {}\nboundaries:\n  cmd: [no-such-tool-xyz]\n"
    generated = "generated:\n  - path: a.txt\n    cmd: [no-such-tool-xyz]\n"
    _ = (tmp_path / "dossier.yaml").write_text(f"{boundaries}{generated}", encoding="utf-8")
    assert check_one("boundaries", tmp_path)[0] == "unknown"
    assert check_one("contracts", tmp_path)[0] == "unknown"


@pytest.mark.parametrize("part", sorted(PARTS))
def test_new_writes_then_keeps(part: str, tmp_path: Path) -> None:
    first = run_cli("new", part, "--root", str(tmp_path))
    assert first.exit_code == 0, first.output
    assert first.output.startswith("wrote")
    again = run_cli("new", part, "--root", str(tmp_path))
    assert again.exit_code == 1
    assert again.output.startswith("exists")
    forced = run_cli("new", part, "--root", str(tmp_path), "--force")
    assert forced.exit_code == 0


def test_new_reasoning_uses_slug_and_passes(tmp_path: Path) -> None:
    assert run_cli("new", "reasoning", "--root", str(tmp_path), "--slug", "pick-yaml").exit_code == 0
    stamp = dt.datetime.now(dt.UTC).date().strftime("%y%m%d")
    assert (tmp_path / "docs" / "decisions" / f"D-{stamp}-pick-yaml.md").is_file()
    assert check_one("decisions", tmp_path)[0] == "ok"


def test_new_dry_run_writes_nothing_and_json(tmp_path: Path) -> None:
    dry = run_cli("new", "design", "--root", str(tmp_path), "--dry-run", "--json")
    assert dry.exit_code == 0, dry.output
    data = _obj(dry.output)
    assert data["schema_version"] == 1
    assert data["dry_run"] is True
    assert [f["action"] for f in _rows(data["files"])] == ["would write", "would write"]
    assert not any(tmp_path.iterdir())
    assert run_cli("new", "design", "--root", str(tmp_path)).exit_code == 0
    kept = _obj(run_cli("new", "design", "--root", str(tmp_path), "--json").output)
    assert kept["exit_code"] == 1
    assert {f["action"] for f in _rows(kept["files"])} == {"kept"}


def test_agent_help_lists_commands_exit_codes_and_json() -> None:
    result = run_cli("agent-help")
    assert result.exit_code == 0
    page = result.output
    assert len(page.splitlines()) < 150
    for word in ("dossier check", "dossier new", "EXIT CODES", "schema_version", *CHECKS, *PARTS):
        assert word in page


def test_standalone_script_pins_this_version() -> None:
    script = (Path(__file__).parents[1] / "standalone" / "dossier.py").read_text(encoding="utf-8")
    assert f"evocaslab-dossier=={__version__}" in script


@pytest.mark.parametrize("part", ["identity", "nope"])
def test_new_refuses_untemplated_part(part: str, tmp_path: Path) -> None:
    assert run_cli("new", part, "--root", str(tmp_path)).exit_code == 2


def test_runs_in_a_bare_temp_repo(tmp_path: Path) -> None:
    """The installed tool, as a subprocess, in a repo with no HQ files: filled templates pass their checks."""
    intro = "# demo\n\nDemo is a small tool that prints a greeting for the user.\n\nStatus: experimental\n\n"
    quick = "## Quick start\n\n```bash\ndemo\n```\n\n"
    links = "[Why](WHY.md) [Design](ARCHITECTURE.md) [Security](SECURITY.md) [Help](CONTRIBUTING.md)\n"
    _ = (tmp_path / "README.md").write_text(f"{intro}{quick}{links}", encoding="utf-8")
    _ = (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "demo"\nversion = "0.3.0"\n', encoding="utf-8"
    )
    for part in PARTS:
        assert run_cli("new", part, cwd=tmp_path).exit_code == 0
    fill_templates(tmp_path)
    run = run_cli("check", "--json", cwd=tmp_path)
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
    assert run.exit_code == 2


def _block_repo(root: Path, page: str) -> str:
    python = json.dumps(sys.executable)
    head = "schema: 1\nkind: cli\nparts: {}\ngenerated:\n"
    entry = f"  - path: README.md\n    block: list\n    cmd: [{python}, -c, \"print('- a')\"]\n"
    _ = (root / "dossier.yaml").write_text(f"{head}{entry}", encoding="utf-8")
    _ = (root / "README.md").write_text(page, encoding="utf-8")
    _ = (root / "pyproject.toml").write_text('[project]\nversion = "1.0.0"\n', encoding="utf-8")
    _ = (root / "CHANGELOG.md").write_text("## 1.0.0\n", encoding="utf-8")
    return run_cli("check", "contracts", "--root", str(root)).stdout.splitlines()[0]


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
    assert "`block` must be" in check_one("contracts", tmp_path)[1]


def test_agent_help_commands_is_a_block_of_usage_lines() -> None:
    result = run_cli("agent-help", "--commands")
    assert result.exit_code == 0
    lines = result.output.splitlines()
    assert lines[0] == "```text"
    assert lines[-1] == "```"
    assert all(ln.startswith("dossier ") for ln in lines[1:-1])
    assert "dossier --version" in lines


def test_encoded_heading_fragment(tmp_path: Path) -> None:
    page = "## Café\n\n[Café](#Caf%C3%A9)\n"
    _ = (tmp_path / "README.md").write_text(page, encoding="utf-8")
    status, msg, _ = check_one("links", tmp_path)
    assert status == "ok", msg


def test_fenced_review_date_is_ignored(tmp_path: Path) -> None:
    page = "```markdown\nReviewed against the code on 2000-01-01\n```\n"
    _ = (tmp_path / "README.md").write_text(page, encoding="utf-8")
    assert check_one("freshness", tmp_path)[0] == "unknown"
