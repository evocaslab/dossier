import datetime as dt
import json
import re
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from typer.testing import CliRunner

from dossier import PACKAGE, __version__, freshness, scaffold
from dossier.checks import CHECKS
from dossier.cli import app
from dossier.model import Result, Status, exit_code

FIXTURES = Path(__file__).parent / "fixtures"
PINNED_TODAY = dt.date(2026, 11, 25)
runner = CliRunner()


@pytest.fixture(autouse=True)
def _pin_today(monkeypatch: pytest.MonkeyPatch) -> None:
    for module in (freshness, scaffold):
        monkeypatch.setattr(module, "today", lambda: PINNED_TODAY)


FIXTURE_CHECKS = sorted(n for n in CHECKS if n != "drift")


@pytest.mark.parametrize("name", FIXTURE_CHECKS)
def test_pass_fixture_is_ok(name: str) -> None:
    assert CHECKS[name](FIXTURES / name / "pass").status is Status.OK


@pytest.mark.parametrize("name", FIXTURE_CHECKS)
def test_fail_fixture_fails(name: str) -> None:
    assert CHECKS[name](FIXTURES / name / "fail").status is Status.FAIL


def test_links_fail_names_both_problems() -> None:
    msg = CHECKS["links"](FIXTURES / "links" / "fail").message
    assert "file not found" in msg
    assert "heading not found" in msg


@pytest.mark.parametrize(
    ("page", "body", "line"),
    [
        ("README.md", "# T\n\n![logo](brand/gone.svg)\n", 3),
        ("README.md", "# T\n\nSee [the guide][g].\n\n[g]: docs/gone.md\n", 5),
        ("README.md", '# T\n\n<a href="docs/gone.md">guide</a>\n', 3),
        ("README.md", '# T\n\n<img src="brand/gone.svg" alt="">\n', 3),
        ("README.md", '# T\n\n<source srcset="brand/ok.svg 1x, brand/gone.svg 2x">\n', 3),
        ("CONTRIBUTING.md", "# C\n\nSee [setup](docs/gone.md).\n", 3),
        ("SECURITY.md", "# S\n\n![x](gone.png)\n", 3),
    ],
)
def test_links_dead_target_in_each_form_names_file_and_line(
    tmp_path: Path, page: str, body: str, line: int
) -> None:
    (tmp_path / "brand").mkdir()
    (tmp_path / "brand" / "ok.svg").write_text("<svg/>", encoding="utf-8")
    (tmp_path / page).write_text(body, encoding="utf-8")
    result = CHECKS["links"](tmp_path)
    assert result.status is Status.FAIL
    assert f"{page}:{line}: " in result.message
    assert "gone" in result.message
    assert "file not found" in result.message


def test_links_live_targets_in_each_form_pass(tmp_path: Path) -> None:
    (tmp_path / "a.svg").write_text("<svg/>", encoding="utf-8")
    page = (
        "# T\n\n![a](a.svg) [r][x] <a href='a.svg'>x</a> <img src=\"a.svg\">"
        ' <source srcset="a.svg 1x, a.svg 2x"> [web](https://example.com/gone)\n\n[x]: a.svg\n'
    )
    (tmp_path / "README.md").write_text(page, encoding="utf-8")
    assert CHECKS["links"](tmp_path).status is Status.OK


def test_links_long_readme_warns_but_passes(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# T\n" + "line\n" * 160, encoding="utf-8")
    result = CHECKS["links"](tmp_path)
    assert result.status is Status.OK
    assert "warning: README.md has" in result.message


def test_links_one_dominant_section_warns_but_passes(tmp_path: Path) -> None:
    body = "# T\n\n## A\n\nshort\n\n## B\n\nshort\n\n## C\n\n" + "long\n" * 50
    (tmp_path / "README.md").write_text(body, encoding="utf-8")
    result = CHECKS["links"](tmp_path)
    assert result.status is Status.OK
    assert "warning: one README.md section" in result.message


def test_dossier_fail_names_missing_part_path_and_reason() -> None:
    msg = CHECKS["dossier"](FIXTURES / "dossier" / "fail").message
    assert "WHY.md not found" in msg or "exempt" in msg


def test_links_without_markdown_is_unknown(tmp_path: Path) -> None:
    assert CHECKS["links"](tmp_path).status is Status.UNKNOWN


def test_dossier_without_file_fails(tmp_path: Path) -> None:
    assert CHECKS["dossier"](tmp_path).status is Status.FAIL


def test_exit_code_unknown_is_not_a_pass() -> None:
    assert exit_code([Result("a", Status.OK, ""), Result("b", Status.UNKNOWN, "")]) == 2
    assert exit_code([Result("a", Status.UNKNOWN, ""), Result("b", Status.FAIL, "")]) == 1
    assert exit_code([Result("a", Status.OK, "")]) == 0
    assert exit_code([]) == 2


def test_version_prints_name_version_package_schema() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.output.strip() == f"dossier {__version__} ({PACKAGE}; dossier.yaml schema 1, json schema 1)"


def test_cli_pass_exit_0_one_line_per_check() -> None:
    root = FIXTURES / "dossier" / "pass"
    result = runner.invoke(app, ["check", "dossier", "--root", str(root)])
    assert result.exit_code == 0
    assert result.output.startswith("ok")
    assert len(result.output.strip().splitlines()) == 1


def test_cli_fail_exit_1() -> None:
    result = runner.invoke(app, ["check", "links", "--root", str(FIXTURES / "links" / "fail")])
    assert result.exit_code == 1


def test_cli_unknown_exit_2(tmp_path: Path) -> None:
    result = runner.invoke(app, ["check", "links", "--root", str(tmp_path)])
    assert result.exit_code == 2
    assert result.output.startswith("unknown")


def test_cli_bad_check_name_exit_2() -> None:
    assert runner.invoke(app, ["check", "nope"]).exit_code == 2


def test_cli_json() -> None:
    result = runner.invoke(
        app, ["check", "front-door", "--json", "--root", str(FIXTURES / "front-door" / "pass")]
    )
    data = json.loads(result.output)
    assert data["schema_version"] == 1
    assert data["results"][0] == {
        "check": "front-door",
        "status": "ok",
        "message": data["results"][0]["message"],
    }
    assert data["exit_code"] == 0


@pytest.mark.parametrize(
    ("name", "fixture", "subject", "code"),
    [
        ("dossier", "dossier/pass", "pass", 0),
        ("dossier", "masthead/ui", "example/ui", 1),
        ("links", None, None, 2),
        (None, None, None, 1),
    ],
)
def test_cli_check_result(
    name: str | None, fixture: str | None, subject: str | None, code: int, tmp_path: Path
) -> None:
    root = FIXTURES / fixture if fixture else tmp_path
    if name is None:
        (root / "dossier.yaml").write_bytes(b"\xff")
    args = ["check", "--root", str(root)]
    if name is not None:
        args.append(name)
    legacy = runner.invoke(app, [*args, "--json"])
    result = runner.invoke(app, [*args, "--format", "check-result"])

    assert result.exit_code == legacy.exit_code == code
    assert result.stderr == ""
    lines = result.stdout.splitlines()
    expected = json.loads(legacy.stdout)["results"]
    schema = FIXTURES / "schema" / "check-result-1.schema.json"
    validator = Draft202012Validator(json.loads(schema.read_text(encoding="utf-8")))
    for line, previous in zip(lines, expected, strict=True):
        record = json.loads(line)
        validator.validate(record)
        assert record == {
            "subject": subject if subject is not None else root.name,
            "check": previous["check"],
            "checker": f"dossier {__version__}",
            "outcome": {"ok": "pass", "fail": "fail", "unknown": "unknown"}[previous["status"]],
            "evidence": previous["message"],
            "confidence": 0 if previous["status"] == "unknown" else 100,
            "weight": 50,
        }


def test_cli_check_result_names_rule_and_part_per_finding() -> None:
    root = FIXTURES / "stories" / "fail"
    result = runner.invoke(app, ["check", "stories", "--root", str(root), "--format", "check-result"])

    assert result.exit_code == 1
    schema = FIXTURES / "schema" / "check-result-1.schema.json"
    validator = Draft202012Validator(json.loads(schema.read_text(encoding="utf-8")))
    records = [json.loads(line) for line in result.stdout.splitlines()]
    assert len(records) > 1
    for record in records:
        validator.validate(record)
        assert record["outcome"] == "fail"
        assert record["check"].startswith("stories.")
        assert record["part"]["kind"] == "file"
        assert record["part"]["id"].startswith("docs/user-stories.md")
    by_rule = {r["check"]: r for r in records}
    assert by_rule["stories.test-not-found"]["part"]["id"].startswith("docs/user-stories.md#US-")
    assert "test_missing" in by_rule["stories.test-not-found"]["evidence"]
    assert by_rule["stories.index"]["part"]["id"] == "docs/user-stories.md"
    assert by_rule["stories.retired-reused"]["part"]["id"] == "docs/user-stories.md#US-2"


def test_cli_check_result_with_json_is_usage_error() -> None:
    result = runner.invoke(app, ["check", "--format", "check-result", "--json"])
    assert result.exit_code == 2
    assert result.stdout == ""
    assert "cannot be used with --json" in re.sub(r"\x1b\[[0-9;]*m", "", result.stderr)


def test_check_all_runs_every_check(tmp_path: Path) -> None:
    result = runner.invoke(app, ["check", "--root", str(tmp_path)])
    assert len(result.output.strip().splitlines()) == len(CHECKS)
    assert result.exit_code == 1


def _reachable_repo(tmp_path: Path, part: str, readme: str, extra: dict[str, str] | None = None) -> Path:
    (tmp_path / "dossier.yaml").write_text(
        f"schema: 1\nkind: cli\nparts:\n  purpose:\n    present: [{part}]\n", encoding="utf-8"
    )
    (tmp_path / "README.md").write_text(readme, encoding="utf-8")
    for name, text in (extra or {}).items():
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return tmp_path


def test_reachable_three_links_away_fails_and_names_file() -> None:
    result = CHECKS["reachable"](FIXTURES / "reachable" / "fail")
    assert result.status is Status.FAIL
    assert "docs/deep.md" in result.message
    assert "docs/why.md" not in result.message


def test_reachable_two_links_away_passes(tmp_path: Path) -> None:
    root = _reachable_repo(
        tmp_path, "docs/b.md", "[a](docs/a.md)\n", {"docs/a.md": "[b](b.md#top)\n", "docs/b.md": "# B\n"}
    )
    assert CHECKS["reachable"](root).status is Status.OK


@pytest.mark.parametrize("link", ["docs/dir/", "docs/dir", "docs/dir/page.md"])
def test_reachable_folder_part_reached_by_folder_or_file_link(tmp_path: Path, link: str) -> None:
    root = _reachable_repo(tmp_path, "docs/dir/", f"[x]({link})\n", {"docs/dir/page.md": "# P\n"})
    assert CHECKS["reachable"](root).status is Status.OK


def test_reachable_folder_part_unlinked_fails(tmp_path: Path) -> None:
    root = _reachable_repo(tmp_path, "docs/dir/", "# R\n", {"docs/dir/page.md": "# P\n"})
    result = CHECKS["reachable"](root)
    assert result.status is Status.FAIL
    assert "docs/dir/" in result.message


def test_reachable_html_link_counts(tmp_path: Path) -> None:
    root = _reachable_repo(tmp_path, "docs/a.md", '<a href="docs/a.md">a</a>\n', {"docs/a.md": "# A\n"})
    assert CHECKS["reachable"](root).status is Status.OK


def test_reachable_agents_and_license_are_exempt(tmp_path: Path) -> None:
    (tmp_path / "dossier.yaml").write_text(
        "schema: 1\nkind: cli\nparts:\n  agents:\n    present: [AGENTS.md]\n"
        "  trust:\n    present: [LICENSE-MIT]\n",
        encoding="utf-8",
    )
    (tmp_path / "README.md").write_text("# R\n", encoding="utf-8")
    (tmp_path / "AGENTS.md").write_text("# A\n", encoding="utf-8")
    (tmp_path / "LICENSE-MIT").write_text("MIT\n", encoding="utf-8")
    assert CHECKS["reachable"](tmp_path).status is Status.OK


def test_reachable_without_readme_or_config_is_unknown(tmp_path: Path) -> None:
    assert CHECKS["reachable"](tmp_path).status is Status.UNKNOWN
    (tmp_path / "README.md").write_text("# R\n", encoding="utf-8")
    assert CHECKS["reachable"](tmp_path).status is Status.UNKNOWN
