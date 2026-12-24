from pathlib import Path

import pytest

from dossier.checks import CHECKS
from dossier.model import Status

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
        ("dossier", Status.OK),
        ("front-door", Status.OK),
        ("reachable", Status.OK),
        ("stories", Status.NOT_APPLICABLE),
        ("decisions", Status.NOT_APPLICABLE),
        ("contracts", Status.NOT_APPLICABLE),
    ],
)
def test_internal_service_passes(tmp_path: Path, name: str, status: Status) -> None:
    root = _repo(tmp_path)
    _ = (root / "pyproject.toml").write_text('[project]\nversion = "1.0.0"\n', encoding="utf-8")
    result = CHECKS[name](root)
    assert result.status is status, result.message


def test_internal_service_without_recovery_link_fails(tmp_path: Path) -> None:
    result = CHECKS["front-door"](_repo(tmp_path, readme=_README.replace("[Recovery](docs/runbook.md)", "")))
    assert result.status is Status.FAIL
    assert "no link to a recovery page" in result.message


def test_recovery_link_without_a_target_fails(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    (root / "docs" / "runbook.md").unlink()
    result = CHECKS["front-door"](root)
    assert "recovery page has no target" in result.message


@pytest.mark.parametrize("kind", ["web", "service"])
@pytest.mark.parametrize("part", ["design", "recovery"])
def test_operated_kinds_require_design_and_recovery(tmp_path: Path, kind: str, part: str) -> None:
    result = CHECKS["dossier"](_repo(tmp_path, _without(part), kind=kind))
    assert result.status is Status.FAIL
    assert f"required part '{part}' is not listed" in result.message


def test_internal_library_needs_only_purpose_and_agents(tmp_path: Path) -> None:
    parts = {k: _PARTS[k] for k in ("purpose", "agents")}
    readme = _RUN + "```bash\njust up\n```\n"
    root = _repo(tmp_path, parts, readme, kind="library")
    assert CHECKS["dossier"](root).status is Status.OK
    assert CHECKS["front-door"](root).status is Status.OK


@pytest.mark.parametrize(
    ("part", "body", "says"),
    [
        ("purpose", "exempt: none", "cannot be exempt"),
        ("agents", "exempt: none", "cannot be exempt"),
        ("agents", "present: [README.md]", "must list AGENTS.md"),
    ],
)
def test_internal_purpose_and_agents_are_firm(tmp_path: Path, part: str, body: str, says: str) -> None:
    result = CHECKS["dossier"](_repo(tmp_path, {**_PARTS, part: body}))
    assert result.status is Status.FAIL
    assert says in result.message


@pytest.mark.parametrize(("old", "says"), [("## Run", "run section"), ("Status: in use", "maturity line")])
def test_internal_readme_needs_a_run_block_and_a_state(tmp_path: Path, old: str, says: str) -> None:
    result = CHECKS["front-door"](_repo(tmp_path, readme=_README.replace(old, "## Other")))
    assert result.status is Status.FAIL
    assert says in result.message


def test_listed_optional_part_is_still_checked(tmp_path: Path) -> None:
    root = _repo(tmp_path, {**_PARTS, "reasoning": "present: [docs/decisions/]"})
    assert CHECKS["dossier"](root).status is Status.FAIL


@pytest.mark.parametrize("profile", ["", "profile: public\n"])
def test_without_profile_key_behaves_as_before(tmp_path: Path, profile: str) -> None:
    root = _repo(tmp_path, _without("recovery"), profile=profile)
    result = CHECKS["dossier"](root)
    assert "required part 'identity' is not listed" in result.message
    assert "install section" in CHECKS["front-door"](root).message
    assert CHECKS["stories"](root).status is Status.UNKNOWN
    assert CHECKS["decisions"](root).status is Status.UNKNOWN


def test_recovery_is_unknown_without_the_profile_key(tmp_path: Path) -> None:
    result = CHECKS["dossier"](_repo(tmp_path, profile=""))
    assert result.status is Status.FAIL
    assert "unknown part(s): recovery" in result.message


def test_unknown_profile_is_refused(tmp_path: Path) -> None:
    result = CHECKS["dossier"](_repo(tmp_path, profile="profile: private\n"))
    assert "profile must be one of public, internal" in result.message
