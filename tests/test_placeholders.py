"""A page left as its template is not a written page: `check placeholders` names what is left."""

import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from dossier.cli import app

runner = CliRunner()
_PARTS = ("purpose", "reasoning", "design", "trust", "help", "agents")


def _check(root: Path) -> tuple[int, str]:
    result = runner.invoke(app, ["check", "placeholders", "--root", str(root)])
    return result.exit_code, result.output


@pytest.mark.parametrize("part", _PARTS)
def test_new_followed_by_check_fails(tmp_path: Path, part: str) -> None:
    assert runner.invoke(app, ["new", part, "--root", str(tmp_path)]).exit_code == 0
    code, output = _check(tmp_path)
    assert code == 1, output


def test_each_placeholder_is_named_with_file_and_line(tmp_path: Path) -> None:
    for part in _PARTS:
        assert runner.invoke(app, ["new", part, "--root", str(tmp_path)]).exit_code == 0
    _, output = _check(tmp_path)
    for page in ("WHY.md", "ARCHITECTURE.md", "docs/user-stories.md", "SECURITY.md", "AGENTS.md"):
        lines = (tmp_path / page).read_text(encoding="utf-8").splitlines()
        for number, line in enumerate(lines, start=1):
            tokens: list[str] = re.findall(r"<[^<>]+>", line)
            for token in tokens:
                assert f"{page}:{number} {token}" in output


def test_new_purpose_leaves_the_check_date_open(tmp_path: Path) -> None:
    assert runner.invoke(app, ["new", "purpose", "--root", str(tmp_path)]).exit_code == 0
    text = (tmp_path / "WHY.md").read_text(encoding="utf-8")
    assert not re.search(r"\d{4}-\d{2}-\d{2}", text)
    assert "<date checked>" in text


@pytest.mark.parametrize(
    "text",
    [
        "```md\nFor <who> who <need>.\n```\n",
        "````md\n```sh\nx\n```\n<who>\n````\n",
        "~~~\n<who>\n~~~\n",
        "Write `<who>` and ``<need>`` there.\n",
        "Text.\n\n    <who>\n",
        "Run `dossier new <part>`, then open <https://example.org> or <br> a line.\n",
    ],
)
def test_a_quoted_placeholder_does_not_fail(tmp_path: Path, text: str) -> None:
    _ = (tmp_path / "WHY.md").write_text(f"# Why\n\n{text}", encoding="utf-8")
    code, output = _check(tmp_path)
    assert code == 0, output


def _page(root: Path, name: str, text: str) -> tuple[int, str]:
    page = root / name
    page.parent.mkdir(parents=True, exist_ok=True)
    _ = page.write_text(text, encoding="utf-8")
    return _check(root)


@pytest.mark.parametrize(
    "text",
    [
        "```yaml\nwhy: render `<state>` as text\n```\n",
        '```yaml\ncmd: "tool check <file>"\n```\n',
        "```yaml\n- cmd: cat <file>\n```\n",
    ],
)
def test_a_quoted_or_command_argument_in_a_story_does_not_fail(tmp_path: Path, text: str) -> None:
    code, output = _page(tmp_path, "docs/user-stories.md", f"# Stories\n\n{text}")
    assert code == 0, output


@pytest.mark.parametrize(
    "text",
    [
        "Write `tool new\n<part>` to start.\n",
        "Write \\<who> there.\n",
        "> ```\n> <who>\n> ```\n",
        "<!-- <who> -->\n",
        "<!--\n\n<who>\n-->\n",
        "| a | ... | b |\n",
    ],
)
def test_more_quoted_text_does_not_fail(tmp_path: Path, text: str) -> None:
    code, output = _page(tmp_path, "WHY.md", f"# Why\n\n{text}")
    assert code == 0, output


@pytest.mark.parametrize(
    ("text", "line"),
    [
        ("For <the main reason, with a\nnumber or a fact>.\n", 3),
        ("- item\n\n    - <who>\n", 5),
        ("A stray ` here.\n- <who>\n- and ` there.\n", 4),
        ("> ```\n> x\n> ```\n<who>\n", 6),
    ],
)
def test_a_placeholder_that_looks_hidden_is_found(tmp_path: Path, text: str, line: int) -> None:
    code, output = _page(tmp_path, "WHY.md", f"# Why\n\n{text}")
    assert code == 1, output
    assert f"WHY.md:{line} <" in output


def test_a_decision_page_keeps_its_empty_cells(tmp_path: Path) -> None:
    code, output = _page(tmp_path, "docs/decisions/D-1.md", "# Choice\n\n| a | ... | b |\n")
    assert code == 1, output


def test_no_page_to_read_is_unknown(tmp_path: Path) -> None:
    code, output = _check(tmp_path)
    assert code == 2, output
