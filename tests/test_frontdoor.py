from pathlib import Path

import pytest

from cli_helper import check_one

_PARTS = ("identity", "purpose", "reasoning", "design", "contract", "trust", "help", "agents")
_HEAD = "# demo\n\nDemo is a small tool that prints a greeting for the user.\n\n"
_USE = "## Install\n\n```bash\nget demo\n```\n\n## Usage\n\n```bash\ndemo\n```\n\n"
_LINKS = (
    "[Why](WHY.md) [Design](ARCHITECTURE.md) "
    "[Security](https://github.com/o/.github/blob/main/SECURITY.md) [Help](CONTRIBUTING.md)\n"
)
_FULL = _HEAD + "Status: beta\n\n" + _USE + _LINKS


def _repo(root: Path, readme: str, exempt: tuple[str, ...] = ()) -> Path:
    for page in ("WHY.md", "ARCHITECTURE.md", "CONTRIBUTING.md"):
        _ = (root / page).write_text("# page\n", encoding="utf-8")
    parts = "".join(
        f"  {p}:\n    exempt: not needed\n" if p in exempt else f"  {p}:\n    present: [README.md]\n"
        for p in _PARTS
    )
    _ = (root / "dossier.yaml").write_text(f"schema: 1\nkind: cli\nparts:\n{parts}", encoding="utf-8")
    _ = (root / "README.md").write_text(readme, encoding="utf-8")
    return root


def test_full_readme_is_ok(tmp_path: Path) -> None:
    status, msg, _ = check_one("front-door", _repo(tmp_path, _FULL))
    assert status == "ok", msg


def test_without_dossier_only_the_opening_is_checked(tmp_path: Path) -> None:
    _ = (tmp_path / "README.md").write_text(_HEAD, encoding="utf-8")
    status, msg, _ = check_one("front-door", tmp_path)
    assert status == "ok", msg


@pytest.mark.parametrize(
    ("old", "new", "says"),
    [
        ("Status: beta", "", "no maturity line"),
        ("Status: beta", "**Status: early.**", "the maturity line has no known word"),
        ("## Install", "## Other", "install section"),
        ("## Usage", "## Use with AI agents", "usage section"),
        ("```bash\nget demo\n```", "text", "install section"),
        ("[Why](WHY.md)", "", "no link to WHY.md"),
        ("[Help](CONTRIBUTING.md)", "", "no link to CONTRIBUTING.md"),
        ("(ARCHITECTURE.md)", "(docs/ARCHITECTURE.md)", "no target"),
    ],
)
def test_each_missing_answer_fails(tmp_path: Path, old: str, new: str, says: str) -> None:
    status, msg, _ = check_one("front-door", _repo(tmp_path, _FULL.replace(old, new)))
    assert status == "fail", msg
    assert says in msg


def test_exempt_part_needs_no_link(tmp_path: Path) -> None:
    readme = _FULL.replace("[Why](WHY.md)", "")
    status, msg, _ = check_one("front-door", _repo(tmp_path, readme, exempt=("reasoning",)))
    assert status == "ok", msg


@pytest.mark.parametrize(
    "line", ["**Status:** in use", "![s](https://www.repostatus.org/badges/latest/active.svg)"]
)
def test_maturity_forms(tmp_path: Path, line: str) -> None:
    status, msg, _ = check_one("front-door", _repo(tmp_path, _FULL.replace("Status: beta", line)))
    assert status == "ok", msg


def test_one_quick_start_answers_install_and_usage(tmp_path: Path) -> None:
    readme = _HEAD + "Status: stable\n\n## Quick start\n\n```bash\nuvx demo\n```\n\n" + _LINKS
    status, msg, _ = check_one("front-door", _repo(tmp_path, readme))
    assert status == "ok", msg
