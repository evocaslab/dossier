from pathlib import Path

import pytest

from cli_helper import check_one

_RUN = "# demo\n\nDemo is a private service that sends the daily report.\n\nStatus: in use\n\n## Run\n\n"
_README = _RUN + "```bash\njust up\n```\n\n[Design](ARCHITECTURE.md) [Recovery](docs/runbook.md)\n"
_PARTS = {
    "purpose": "present: [README.md]",
    "agents": "present: [AGENTS.md]",
    "design": "present: [ARCHITECTURE.md]",
    "recovery": "present: [docs/runbook.md]",
}


def _repo(
    root: Path,
    parts: dict[str, str] = _PARTS,
    readme: str = _README,
    kind: str = "service",
    profile: str = "profile: internal\n",
) -> Path:
    (root / "docs").mkdir(exist_ok=True)
    for page in ("AGENTS.md", "ARCHITECTURE.md", "docs/runbook.md"):
        _ = (root / page).write_text("# page\n", encoding="utf-8")
    listed = "".join(f"  {name}:\n    {body}\n" for name, body in parts.items())
    text = f"schema: 1\nkind: {kind}\n{profile}parts:\n{listed}"
    _ = (root / "dossier.yaml").write_text(text, encoding="utf-8")
    _ = (root / "README.md").write_text(readme, encoding="utf-8")
    return root


def _without(name: str) -> dict[str, str]:
    return {k: v for k, v in _PARTS.items() if k != name}


@pytest.mark.parametrize(
    ("name", "status"),
    [
        ("dossier", "ok"),
        ("front-door", "ok"),
        ("reachable", "ok"),
        ("stories", "n-a"),
        ("decisions", "n-a"),
        ("contracts", "n-a"),
    ],
)
def test_internal_service_passes(tmp_path: Path, name: str, status: str) -> None:
    root = _repo(tmp_path)
    _ = (root / "pyproject.toml").write_text('[project]\nversion = "1.0.0"\n', encoding="utf-8")
    got, msg, _ = check_one(name, root)
    assert got == status, msg


def test_internal_service_without_recovery_link_fails(tmp_path: Path) -> None:
    status, msg, _ = check_one(
        "front-door", _repo(tmp_path, readme=_README.replace("[Recovery](docs/runbook.md)", ""))
    )
    assert status == "fail", msg
    assert "no link to a recovery page" in msg


def test_recovery_link_without_a_target_fails(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    (root / "docs" / "runbook.md").unlink()
    _, msg, _ = check_one("front-door", root)
    assert "recovery page has no target" in msg


@pytest.mark.parametrize("kind", ["web", "service"])
@pytest.mark.parametrize("part", ["design", "recovery"])
def test_operated_kinds_require_design_and_recovery(tmp_path: Path, kind: str, part: str) -> None:
    status, msg, _ = check_one("dossier", _repo(tmp_path, _without(part), kind=kind))
    assert status == "fail", msg
    assert f"required part '{part}' is not listed" in msg


def test_internal_library_needs_only_purpose_and_agents(tmp_path: Path) -> None:
    parts = {k: _PARTS[k] for k in ("purpose", "agents")}
    readme = _RUN + "```bash\njust up\n```\n"
    root = _repo(tmp_path, parts, readme, kind="library")
    assert check_one("dossier", root)[0] == "ok"
    assert check_one("front-door", root)[0] == "ok"


@pytest.mark.parametrize(
    ("part", "body", "says"),
    [
        ("purpose", "exempt: none", "cannot be exempt"),
        ("agents", "exempt: none", "cannot be exempt"),
        ("agents", "present: [README.md]", "must list AGENTS.md"),
    ],
)
def test_internal_purpose_and_agents_are_firm(tmp_path: Path, part: str, body: str, says: str) -> None:
    status, msg, _ = check_one("dossier", _repo(tmp_path, {**_PARTS, part: body}))
    assert status == "fail", msg
    assert says in msg


@pytest.mark.parametrize(("old", "says"), [("## Run", "run section"), ("Status: in use", "maturity line")])
def test_internal_readme_needs_a_run_block_and_a_state(tmp_path: Path, old: str, says: str) -> None:
    status, msg, _ = check_one("front-door", _repo(tmp_path, readme=_README.replace(old, "## Other")))
    assert status == "fail", msg
    assert says in msg


def test_listed_optional_part_is_still_checked(tmp_path: Path) -> None:
    root = _repo(tmp_path, {**_PARTS, "reasoning": "present: [docs/decisions/]"})
    assert check_one("dossier", root)[0] == "fail"


@pytest.mark.parametrize("profile", ["", "profile: public\n"])
def test_without_profile_key_behaves_as_before(tmp_path: Path, profile: str) -> None:
    root = _repo(tmp_path, _without("recovery"), profile=profile)
    _, msg, _ = check_one("dossier", root)
    assert "required part 'identity' is not listed" in msg
    assert "install section" in check_one("front-door", root)[1]
    assert check_one("stories", root)[0] == "unknown"
    assert check_one("decisions", root)[0] == "unknown"


def test_recovery_is_unknown_without_the_profile_key(tmp_path: Path) -> None:
    status, msg, _ = check_one("dossier", _repo(tmp_path, profile=""))
    assert status == "fail", msg
    assert "unknown part(s): recovery" in msg


def test_unknown_profile_is_refused(tmp_path: Path) -> None:
    _, msg, _ = check_one("dossier", _repo(tmp_path, profile="profile: private\n"))
    assert "profile must be one of public, internal" in msg


def test_user_guide_is_not_a_run_section(tmp_path: Path) -> None:
    root = _repo(tmp_path, readme=_README.replace("## Run", "## User guide"))
    status, msg, _ = check_one("front-door", root)
    assert status == "fail", msg
    assert "no run section" in msg


def test_encoded_recovery_link(tmp_path: Path) -> None:
    parts = {**_PARTS, "recovery": "present: [docs/run book.md]"}
    root = _repo(tmp_path, parts, _README.replace("runbook.md", "run%20book.md"))
    _ = (root / "docs/runbook.md").rename(root / "docs/run book.md")
    status, msg, _ = check_one("front-door", root)
    assert status == "ok", msg
