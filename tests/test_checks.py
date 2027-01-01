import datetime as dt
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Protocol, cast

import pytest
from jsonschema import Draft202012Validator

from cli_helper import CHECKS, PACKAGE, __version__, as_list, as_map, check_one, parse_json, run_cli

FIXTURES = Path(__file__).parent / "fixtures"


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


FIXTURE_CHECKS = sorted(n for n in CHECKS if n != "drift")


def _dated_today(name: str, folder: Path, work: Path) -> Path:
    """Return `folder`; for `freshness`, a copy dated today, so the fixture's dates never age out.

    The checked tool is a subprocess: its clock cannot be pinned from here.
    """
    if name != "freshness":
        return folder
    copy = shutil.copytree(folder, work / "repo")
    today = dt.datetime.now(dt.UTC).astimezone().date().isoformat()
    for page in copy.rglob("*.md"):
        text = page.read_text(encoding="utf-8")
        _ = page.write_text(re.sub(r"\d{4}-\d{2}-\d{2}", today, text), encoding="utf-8")
    return copy


@pytest.mark.parametrize("name", FIXTURE_CHECKS)
def test_pass_fixture_is_ok(name: str, tmp_path: Path) -> None:
    assert check_one(name, _dated_today(name, FIXTURES / name / "pass", tmp_path))[0] == "ok"


@pytest.mark.parametrize("name", FIXTURE_CHECKS)
def test_fail_fixture_fails(name: str) -> None:
    assert check_one(name, FIXTURES / name / "fail")[0] == "fail"


def test_links_fail_names_both_problems() -> None:
    msg = check_one("links", FIXTURES / "links" / "fail")[1]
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
    status, msg, _ = check_one("links", tmp_path)
    assert status == "fail", msg
    assert f"{page}:{line}: " in msg
    assert "gone" in msg
    assert "file not found" in msg


def test_links_live_targets_in_each_form_pass(tmp_path: Path) -> None:
    _ = (tmp_path / "a.svg").write_text("<svg/>", encoding="utf-8")
    page = (
        "# T\n\n![a](a.svg) [r][x] <a href='a.svg'>x</a> <img src=\"a.svg\">"
        ' <source srcset="a.svg 1x, a.svg 2x"> [web](https://example.com/gone)\n\n[x]: a.svg\n'
    )
    _ = (tmp_path / "README.md").write_text(page, encoding="utf-8")
    assert check_one("links", tmp_path)[0] == "ok"


def test_links_in_code_are_not_checked(tmp_path: Path) -> None:
    page = (
        "# T\n\n`[x](#a/b)` and ``a ` [y](gone.md)`` and `a span\n[z](gone.md) wrapped`.\n\n"
        "```md\n[f](gone.md)\n```\n\n````md\n```\n[n](gone.md)\n```\n````\n\n> ~~~\n> [q](gone.md)\n> ~~~\n"
    )
    _ = (tmp_path / "README.md").write_text(page, encoding="utf-8")
    status, msg, _ = check_one("links", tmp_path)
    assert status == "ok", msg
    assert msg.startswith("0 relative link(s)")


def test_links_beside_code_are_still_checked(tmp_path: Path) -> None:
    page = "# T\n\n[`a`](one.md) `b`\n\n- item\n\n    more of it: [c](two.md)\n\n\\`[d](three.md)\\`\n"
    _ = (tmp_path / "README.md").write_text(page, encoding="utf-8")
    message = check_one("links", tmp_path)[1]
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
    status, msg, _ = check_one("links", tmp_path)
    assert status == "ok", msg


def test_links_accept_an_explicit_html_anchor(tmp_path: Path) -> None:
    page = (
        "# T\n\n[a](#Size-Budget) [b](#old-name) [c](#in-code)\n\n"
        '<a id="size-budget"></a>\n\n## Limits\n\n<a name=\'old-name\'></a>Text\n\n`<a id="in-code">`\n'
    )
    _ = (tmp_path / "README.md").write_text(page, encoding="utf-8")
    assert check_one("links", tmp_path)[1] == "1 broken: README.md:3: #in-code (heading not found)"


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
    status, msg, _ = check_one("links", tmp_path)
    assert status == "ok", msg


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
    assert "#x (heading not found)" in check_one("links", tmp_path)[1]


@pytest.mark.parametrize("part", ["<a ", "<a b ", "<a b='", "<a b=\"' "])
def test_links_reads_a_long_line_of_open_tags_fast(tmp_path: Path, part: str) -> None:
    limit_s = 5  # it takes well under a second; the time must not grow with the square of the length
    page = "# T\n\n[a](#x)\n\n" + part * 20_000 + "\n"
    _ = (tmp_path / "README.md").write_text(page, encoding="utf-8")
    start = time.monotonic()
    status, msg, _ = check_one("links", tmp_path)
    assert time.monotonic() - start < limit_s
    # The long line is read to its end and finds no anchor in it; giving up early is not a pass.
    assert status == "fail", msg
    assert "#x (heading not found)" in msg


def test_links_refuse_a_file_outside_the_repo(tmp_path: Path) -> None:
    _ = (tmp_path / "beside.md").write_text("# B\n", encoding="utf-8")
    repo = tmp_path / "repo"
    (repo / "pkg").mkdir(parents=True)
    for page in ("other.md", "pkg/README.md"):
        _ = (repo / page).write_text("# T\n\n[a](../other.md) [b](../../beside.md)\n", encoding="utf-8")
    message = check_one("links", repo / "pkg")[1]
    assert "../other.md (outside the repo)" in message
    _ = subprocess.run(["git", "init", "-q", str(repo)], check=True)  # noqa: S603, S607
    message = check_one("links", repo / "pkg")[1]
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
    assert check_one("links", tmp_path)[0] == "ok"


@pytest.mark.parametrize(("anchor", "status"), [("install-", "ok"), ("install", "fail")])
def test_links_heading_with_an_icon_has_githubs_anchor(tmp_path: Path, anchor: str, status: str) -> None:
    page = f"# T\n\n[install](#{anchor})\n\n## Install 📦\n"
    _ = (tmp_path / "README.md").write_text(page, encoding="utf-8")
    assert check_one("links", tmp_path)[0] == status


def _shape_repo(root: Path, readme: str, config: str = "") -> Path:
    _ = (root / "dossier.yaml").write_text(f"schema: 1\nkind: cli\nparts: {{}}\n{config}", encoding="utf-8")
    _ = (root / "README.md").write_text(readme, encoding="utf-8")
    return root


_SHAPE_RULES = (
    "lines",
    "words before the first code block",
    "line 7 repeats line 3",
    "docs/lost.md",
    "`Use`: end it with 🚀",
)


def test_readme_shape_strict_fails_with_each_rule() -> None:
    status, msg, _ = check_one("readme-shape", FIXTURES / "readme-shape" / "fail")
    assert status == "fail", msg
    assert all(rule in msg for rule in _SHAPE_RULES), msg
    assert "docs/linked.md" not in msg


def test_readme_shape_warns_by_default(tmp_path: Path) -> None:
    root = shutil.copytree(FIXTURES / "readme-shape" / "fail", tmp_path / "repo")
    page = (root / "README.md").read_text(encoding="utf-8") + "\n" * 100
    status, msg, _ = check_one("readme-shape", _shape_repo(root, page))
    assert status == "ok", msg
    assert "warning:" in msg
    assert all(rule in msg for rule in _SHAPE_RULES), msg


def test_readme_shape_one_dominant_section_warns(tmp_path: Path) -> None:
    body = "# T\n\n## A\n\nshort\n\n## B\n\nshort\n\n## C\n\n" + "long\n" * 50
    status, msg, _ = check_one("readme-shape", _shape_repo(tmp_path, body))
    assert status == "ok", msg
    assert "warning: one section has" in msg


def test_readme_shape_limit_replaces_the_aim(tmp_path: Path) -> None:
    config = "readme_shape: {max_lines: 120}\n"
    status, msg, _ = check_one("readme-shape", _shape_repo(tmp_path, "# T\n" * 120, config))
    assert (status, msg) == ("ok", "README.md has 120 lines (limit 120)")
    status, msg, _ = check_one("readme-shape", _shape_repo(tmp_path, "# T\n" * 121, config))
    assert status == "fail", msg


def test_readme_shape_check_result_names_each_rule_once(tmp_path: Path) -> None:
    root = _shape_repo(tmp_path, "# T\n" * 15, "readme_shape: {max_lines: 10}\n")
    result = run_cli("check", "readme-shape", "--root", str(root), "--format", "check-result")
    assert result.exit_code == 1
    records = [_obj(line) for line in result.stdout.splitlines()]
    assert [record["check"] for record in records] == ["readme-shape.length"]


@pytest.mark.parametrize(("limit", "status"), [(90, "ok"), (100, "ok"), (110, "fail")])
def test_readme_shape_limit_may_only_go_down(tmp_path: Path, limit: int, status: str) -> None:
    git = shutil.which("git")
    assert git is not None
    root = _shape_repo(tmp_path, "# T\n", "readme_shape: {max_lines: 100}\n")
    identity = ("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false")
    for args in (("init", "-q"), ("add", "."), (*identity, "commit", "-q", "-m", "one")):
        _ = subprocess.run([git, *args], cwd=root, check=True)  # noqa: S603 - fixed git argv in test temp repo
    got, msg, _ = check_one(
        "readme-shape", _shape_repo(root, "# T\n", f"readme_shape: {{max_lines: {limit}}}\n")
    )
    assert got == status, msg


@pytest.mark.parametrize("body", ["[1]", "{max_lines: 0}", "{max_lines: many}", "{strict: 1}"])
def test_readme_shape_bad_settings_fail_the_dossier_check(tmp_path: Path, body: str) -> None:
    status, msg, _ = check_one("dossier", _shape_repo(tmp_path, "# T\n", f"readme_shape: {body}\n"))
    assert status == "fail", msg
    assert "readme_shape" in msg


def test_dossier_fail_names_missing_part_path_and_reason() -> None:
    msg = check_one("dossier", FIXTURES / "dossier" / "fail")[1]
    assert "WHY.md not found" in msg or "exempt" in msg


def test_links_without_markdown_is_unknown(tmp_path: Path) -> None:
    assert check_one("links", tmp_path)[0] == "unknown"


def test_dossier_without_file_fails(tmp_path: Path) -> None:
    assert check_one("dossier", tmp_path)[0] == "fail"


def test_version_prints_name_version_package_schema() -> None:
    result = run_cli("--version")
    assert result.exit_code == 0
    assert result.output.strip() == f"dossier {__version__} ({PACKAGE}; dossier.yaml schema 1, json schema 1)"


def test_cli_pass_exit_0_one_line_per_check() -> None:
    root = FIXTURES / "dossier" / "pass"
    result = run_cli("check", "dossier", "--root", str(root))
    assert result.exit_code == 0
    assert result.output.startswith("ok")
    assert len(result.output.strip().splitlines()) == 2  # the check and the summary


def test_cli_fail_exit_1() -> None:
    result = run_cli("check", "links", "--root", str(FIXTURES / "links" / "fail"))
    assert result.exit_code == 1


def test_cli_unknown_exit_2(tmp_path: Path) -> None:
    result = run_cli("check", "links", "--root", str(tmp_path))
    assert result.exit_code == 2
    assert result.output.startswith("unknown")


def test_cli_bad_check_name_exit_2() -> None:
    assert run_cli("check", "nope").exit_code == 2


def test_cli_json() -> None:
    result = run_cli("check", "front-door", "--json", "--root", str(FIXTURES / "front-door" / "pass"))
    data = _obj(result.output)
    assert data["schema_version"] == 1
    first = _rows(data["results"])[0]
    message = first["message"]
    assert isinstance(message, str)
    assert message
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
    legacy = run_cli(*args, "--json")
    result = run_cli(*args, "--format", "check-result")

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
    result = run_cli("check", "stories", "--root", str(root), "--format", "check-result")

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
    result = run_cli("check", "--format", "check-result", "--json")
    assert result.exit_code == 2
    assert result.stdout == ""
    assert "cannot be used with --json" in re.sub(r"\x1b\[[0-9;]*m", "", result.stderr)


def test_check_all_runs_every_check(tmp_path: Path) -> None:
    result = run_cli("check", "--root", str(tmp_path))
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
    status, msg, _ = check_one("reachable", FIXTURES / "reachable" / "fail")
    assert status == "fail", msg
    assert "docs/deep.md" in msg
    assert "docs/why.md" not in msg


def test_reachable_two_links_away_passes(tmp_path: Path) -> None:
    root = _reachable_repo(
        tmp_path, "docs/b.md", "[a](docs/a.md)\n", {"docs/a.md": "[b](b.md#top)\n", "docs/b.md": "# B\n"}
    )
    assert check_one("reachable", root)[0] == "ok"


@pytest.mark.parametrize("link", ["docs/dir/", "docs/dir", "docs/dir/page.md"])
def test_reachable_folder_part_reached_by_folder_or_file_link(tmp_path: Path, link: str) -> None:
    root = _reachable_repo(tmp_path, "docs/dir/", f"[x]({link})\n", {"docs/dir/page.md": "# P\n"})
    assert check_one("reachable", root)[0] == "ok"


def test_reachable_folder_part_unlinked_fails(tmp_path: Path) -> None:
    root = _reachable_repo(tmp_path, "docs/dir/", "# R\n", {"docs/dir/page.md": "# P\n"})
    status, msg, _ = check_one("reachable", root)
    assert status == "fail", msg
    assert "docs/dir/" in msg


def test_reachable_html_link_counts(tmp_path: Path) -> None:
    root = _reachable_repo(tmp_path, "docs/a.md", '<a href="docs/a.md">a</a>\n', {"docs/a.md": "# A\n"})
    assert check_one("reachable", root)[0] == "ok"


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
    assert check_one("reachable", tmp_path)[0] == "n-a"


def test_reachable_without_readme_or_config_is_unknown(tmp_path: Path) -> None:
    assert check_one("reachable", tmp_path)[0] == "unknown"
    _ = (tmp_path / "README.md").write_text("# R\n", encoding="utf-8")
    assert check_one("reachable", tmp_path)[0] == "unknown"
