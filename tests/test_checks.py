import datetime as dt
import re
import subprocess
import time
from pathlib import Path
from typing import Protocol, cast

import pytest
from jsonschema import Draft202012Validator
from typer.testing import CliRunner

from dossier import PACKAGE, __version__, freshness, scaffold
from dossier.checks import CHECKS
from dossier.cli import app
from dossier.model import Result, Status, as_list, as_map, exit_code, parse_json

FIXTURES = Path(__file__).parent / "fixtures"
PINNED_TODAY = dt.date(2026, 11, 25)
runner = CliRunner()


class _Validator(Protocol):
    """The one validator method the tests call (the jsonschema stubs leave it untyped)."""

    def validate(self, instance: object) -> None:
        """Raise when `instance` does not match the schema."""


def _check_result_validator() -> _Validator:
    schema = FIXTURES / "schema" / "check-result-1.schema.json"
    return cast("_Validator", Draft202012Validator(_obj(schema.read_text(encoding="utf-8"))))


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
    _ = (tmp_path / "brand" / "ok.svg").write_text("<svg/>", encoding="utf-8")
    _ = (tmp_path / page).write_text(body, encoding="utf-8")
    result = CHECKS["links"](tmp_path)
    assert result.status is Status.FAIL
    assert f"{page}:{line}: " in result.message
    assert "gone" in result.message
    assert "file not found" in result.message


def test_links_live_targets_in_each_form_pass(tmp_path: Path) -> None:
    _ = (tmp_path / "a.svg").write_text("<svg/>", encoding="utf-8")
    page = (
        "# T\n\n![a](a.svg) [r][x] <a href='a.svg'>x</a> <img src=\"a.svg\">"
        ' <source srcset="a.svg 1x, a.svg 2x"> [web](https://example.com/gone)\n\n[x]: a.svg\n'
    )
    _ = (tmp_path / "README.md").write_text(page, encoding="utf-8")
    assert CHECKS["links"](tmp_path).status is Status.OK


def test_links_in_code_are_not_checked(tmp_path: Path) -> None:
    page = (
        "# T\n\n`[x](#a/b)` and ``a ` [y](gone.md)`` and `a span\n[z](gone.md) wrapped`.\n\n"
        "```md\n[f](gone.md)\n```\n\n````md\n```\n[n](gone.md)\n```\n````\n\n> ~~~\n> [q](gone.md)\n> ~~~\n"
    )
    _ = (tmp_path / "README.md").write_text(page, encoding="utf-8")
    result = CHECKS["links"](tmp_path)
    assert result.status is Status.OK
    assert result.message.startswith("0 relative link(s)")


def test_links_beside_code_are_still_checked(tmp_path: Path) -> None:
    page = "# T\n\n[`a`](one.md) `b`\n\n- item\n\n    more of it: [c](two.md)\n\n\\`[d](three.md)\\`\n"
    _ = (tmp_path / "README.md").write_text(page, encoding="utf-8")
    message = CHECKS["links"](tmp_path).message
    assert "3 broken" in message
    assert "README.md:3: one.md" in message
    assert "README.md:7: two.md" in message
    assert "README.md:9: three.md" in message


def test_links_anchor_keeps_underscores_inside_words(tmp_path: Path) -> None:
    page = (
        "# T\n\n[a](#ui_icons-uiiconskey) [b](#an-emphasised-word) [c](#_slug-helper)\n\n"
        "## UI_ICONS, uiIconsKey\n\n## An _emphasised_ __word__\n\n## `_slug` helper\n"
    )
    _ = (tmp_path / "README.md").write_text(page, encoding="utf-8")
    result = CHECKS["links"](tmp_path)
    assert result.status is Status.OK, result.message


def test_links_accept_an_explicit_html_anchor(tmp_path: Path) -> None:
    page = (
        "# T\n\n[a](#Size-Budget) [b](#old-name) [c](#in-code)\n\n"
        '<a id="size-budget"></a>\n\n## Limits\n\n<a name=\'old-name\'></a>Text\n\n`<a id="in-code">`\n'
    )
    _ = (tmp_path / "README.md").write_text(page, encoding="utf-8")
    assert CHECKS["links"](tmp_path).message == "1 broken: README.md:3: #in-code (heading not found)"


@pytest.mark.parametrize(
    "html",
    [
        "<a id=x>",
        "<a id=x></a>",
        '<a name="y" id="x">',
        '<a\n  class="c"\n  id="x"\n>',
        '<p title="1 > 0" id="x">',
        "- item\n\n    <a id='x'></a>",
        '<br id="x"/>',
        '\\\\<a id="x">',
    ],
)
def test_links_accept_each_form_of_an_html_anchor(tmp_path: Path, html: str) -> None:
    _ = (tmp_path / "README.md").write_text(f"# T\n\n[a](#x)\n\n{html}\n", encoding="utf-8")
    result = CHECKS["links"](tmp_path)
    assert result.status is Status.OK, result.message


@pytest.mark.parametrize(
    "html",
    [
        '<!-- <a id="x"> -->',
        '<!--\n<a id="x">\n-->',
        '\\<a id="x">',
        "<a title=' id=\"x\"'>",
        '<a data-id="x">',
        '<p name="x">',
        '<a id="x"',
        '```html\n<a id="x">\n```',
    ],
)
def test_links_refuse_what_is_no_html_anchor(tmp_path: Path, html: str) -> None:
    _ = (tmp_path / "README.md").write_text(f"# T\n\n[a](#x)\n\n{html}\n", encoding="utf-8")
    assert "#x (heading not found)" in CHECKS["links"](tmp_path).message


@pytest.mark.parametrize("part", ["<a ", "<a b ", "<a b='", "<a b=\"' "])
def test_links_reads_a_long_line_of_open_tags_fast(tmp_path: Path, part: str) -> None:
    limit_s = 5  # it takes well under a second; the time must not grow with the square of the length
    page = "# T\n\n[a](#x)\n\n" + part * 20_000 + "\n"
    _ = (tmp_path / "README.md").write_text(page, encoding="utf-8")
    start = time.process_time()
    _ = CHECKS["links"](tmp_path)
    assert time.process_time() - start < limit_s


def test_links_refuse_a_file_outside_the_repo(tmp_path: Path) -> None:
    _ = (tmp_path / "beside.md").write_text("# B\n", encoding="utf-8")
    repo = tmp_path / "repo"
    (repo / "pkg").mkdir(parents=True)
    for page in ("other.md", "pkg/README.md"):
        _ = (repo / page).write_text("# T\n\n[a](../other.md) [b](../../beside.md)\n", encoding="utf-8")
    message = CHECKS["links"](repo / "pkg").message
    assert "../other.md (outside the repo)" in message
    _ = subprocess.run(["git", "init", "-q", str(repo)], check=True)  # noqa: S603, S607
    message = CHECKS["links"](repo / "pkg").message
    assert message == "1 broken: README.md:3: ../../beside.md (outside the repo)"


def test_links_skips_gitignored_folders(tmp_path: Path) -> None:
    _ = subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)  # noqa: S603, S607
    _ = (tmp_path / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
    _ = (tmp_path / "README.md").write_text("# T\n\nsee [docs](docs/a.md)\n", encoding="utf-8")
    (tmp_path / "docs" / "node_modules" / "pkg").mkdir(parents=True)
    _ = (tmp_path / "docs" / "a.md").write_text("# A\n", encoding="utf-8")
    _ = (tmp_path / "docs" / "node_modules" / "pkg" / "x.md").write_text(
        "[gone](nope.md)\n", encoding="utf-8"
    )
    assert CHECKS["links"](tmp_path).status is Status.OK


def test_links_long_readme_warns_but_passes(tmp_path: Path) -> None:
    _ = (tmp_path / "README.md").write_text("# T\n" + "line\n" * 160, encoding="utf-8")
    result = CHECKS["links"](tmp_path)
    assert result.status is Status.OK
    assert "warning: README.md has" in result.message


def test_links_one_dominant_section_warns_but_passes(tmp_path: Path) -> None:
    body = "# T\n\n## A\n\nshort\n\n## B\n\nshort\n\n## C\n\n" + "long\n" * 50
    _ = (tmp_path / "README.md").write_text(body, encoding="utf-8")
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
    assert len(result.output.strip().splitlines()) == 2  # the check and the summary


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
    data = _obj(result.output)
    assert data["schema_version"] == 1
    first = _rows(data["results"])[0]
    assert first == {"check": "front-door", "status": "ok", "message": first["message"]}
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
        _ = (root / "dossier.yaml").write_bytes(b"\xff")
    args = ["check", "--root", str(root)]
    if name is not None:
        args.append(name)
    legacy = runner.invoke(app, [*args, "--json"])
    result = runner.invoke(app, [*args, "--format", "check-result"])

    assert result.exit_code == legacy.exit_code == code
    assert result.stderr == ""
    lines = result.stdout.splitlines()
    expected = _rows(_obj(legacy.stdout)["results"])
    validator = _check_result_validator()
    for line, previous in zip(lines, expected, strict=True):
        record = _obj(line)
        validator.validate(record)
        assert record == {
            "subject": subject if subject is not None else root.name,
            "check": previous["check"],
            "checker": f"dossier {__version__}",
            "outcome": {"ok": "pass"}.get(str(previous["status"]), previous["status"]),
            "evidence": previous["message"],
            "confidence": 0 if previous["status"] == "unknown" else 100,
            "weight": 50,
        }


def test_cli_check_result_names_rule_and_part_per_finding() -> None:
    root = FIXTURES / "stories" / "fail"
    result = runner.invoke(app, ["check", "stories", "--root", str(root), "--format", "check-result"])

    assert result.exit_code == 1
    validator = _check_result_validator()
    records = [_obj(line) for line in result.stdout.splitlines()]
    assert len(records) > 1
    for record in records:
        validator.validate(record)
        assert record["outcome"] == "fail"
        assert str(record["check"]).startswith("stories.")
        part = _row(record["part"])
        assert part["kind"] == "file"
        assert str(part["id"]).startswith("docs/user-stories.md")
    by_rule = {str(r["check"]): r for r in records}
    not_found = by_rule["stories.test-not-found"]
    assert str(_row(not_found["part"])["id"]).startswith("docs/user-stories.md#US-")
    assert "test_missing" in str(not_found["evidence"])
    assert _row(by_rule["stories.index"]["part"])["id"] == "docs/user-stories.md"
    assert _row(by_rule["stories.retired-reused"]["part"])["id"] == "docs/user-stories.md#US-2"


def test_cli_check_result_with_json_is_usage_error() -> None:
    result = runner.invoke(app, ["check", "--format", "check-result", "--json"])
    assert result.exit_code == 2
    assert result.stdout == ""
    assert "cannot be used with --json" in re.sub(r"\x1b\[[0-9;]*m", "", result.stderr)


def test_check_all_runs_every_check(tmp_path: Path) -> None:
    result = runner.invoke(app, ["check", "--root", str(tmp_path)])
    assert len(result.output.strip().splitlines()) == len(CHECKS) + 1  # and the summary
    assert result.exit_code == 1


def _reachable_repo(tmp_path: Path, part: str, readme: str, extra: dict[str, str] | None = None) -> Path:
    _ = (tmp_path / "dossier.yaml").write_text(
        f"schema: 1\nkind: cli\nparts:\n  purpose:\n    present: [{part}]\n", encoding="utf-8"
    )
    _ = (tmp_path / "README.md").write_text(readme, encoding="utf-8")
    for name, text in (extra or {}).items():
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        _ = target.write_text(text, encoding="utf-8")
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
    _ = (tmp_path / "dossier.yaml").write_text(
        """\
schema: 1
kind: cli
parts:
  agents:
    present: [AGENTS.md]
  trust:
    present: [LICENSE-MIT]
""",
        encoding="utf-8",
    )
    _ = (tmp_path / "README.md").write_text("# R\n", encoding="utf-8")
    _ = (tmp_path / "AGENTS.md").write_text("# A\n", encoding="utf-8")
    _ = (tmp_path / "LICENSE-MIT").write_text("MIT\n", encoding="utf-8")
    assert CHECKS["reachable"](tmp_path).status is Status.NOT_APPLICABLE


def test_reachable_without_readme_or_config_is_unknown(tmp_path: Path) -> None:
    assert CHECKS["reachable"](tmp_path).status is Status.UNKNOWN
    _ = (tmp_path / "README.md").write_text("# R\n", encoding="utf-8")
    assert CHECKS["reachable"](tmp_path).status is Status.UNKNOWN
