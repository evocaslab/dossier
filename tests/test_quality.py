import datetime as dt
from pathlib import Path

import pytest
from typer.testing import CliRunner

from dossier import quality
from dossier.cli import app
from dossier.model import Status

FIXTURES = Path(__file__).parent / "fixtures" / "quality"
runner = CliRunner()

ENTRY = """\
id: QA-1
attribute: Reliability
statement: When the database is lost, the system shall be restored within one hour.
measure_from: "backup.yaml#services.app.rto"
check:
  kind: test
  ref: "tests/test_restore.py: test_restore"
status: enforced
source: "AGENTS.md:1"
stories: [US-1]
decisions: [D-261101-bundles]
"""


@pytest.fixture(autouse=True)
def _pin_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(quality, "today", lambda: dt.date(2026, 12, 1))


def _put(root: Path, name: str, text: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(text, encoding="utf-8")


def _repo(root: Path, entry: str = ENTRY, *, tail: str = "") -> Path:
    """Write a repo whose one requirement is `entry`, with a current index."""
    _put(root, "AGENTS.md", "# Agents\nConformance: hook-ids\n")
    _put(root, "backup.yaml", "services:\n  - name: app\n    rto: 1 hour\n")
    _put(root, "tests/test_restore.py", "def test_restore() -> None:\n    pass\n")
    _put(root, "docs/user-stories.md", "## US-1: restore\n")
    _put(root, "docs/decisions/D-261101-bundles.md", "# Bundles\n")
    _put(root, ".pre-commit-config.yaml", "repos:\n  - hooks:\n      - id: backup-drill\n")
    _put(root, "justfile", "web-test *ARGS:\n    pnpm test\n")
    page = (
        "# Quality\n\n<!-- quality-index:start -->\n<!-- quality-index:end -->\n\n"
        f"## QA-1: Back within an hour\n\n```yaml\n{entry}```\n{tail}"
    )
    _put(root, "docs/quality.md", page)
    _ = quality.write(root)
    return root


def _rules(root: Path) -> set[str]:
    return {f.rule for f in quality.check(root).findings}


def test_quality_valid_page_passes(tmp_path: Path) -> None:
    result = quality.check(_repo(tmp_path))
    assert (result.status, result.findings) == (Status.OK, ())


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('kind: test\n  ref: "tests/test_restore.py: test_restore"', "kind: gate\n  ref: backup-drill"),
        ('kind: test\n  ref: "tests/test_restore.py: test_restore"', "kind: gate\n  ref: web-test"),
        ('kind: test\n  ref: "tests/test_restore.py: test_restore"', "kind: conformance\n  ref: hook-ids"),
        ('ref: "tests/test_restore.py: test_restore"', "ref: test_restore"),
        ('source: "AGENTS.md:1"', "source: R-2611250811-1e72"),
        ('source: "AGENTS.md:1"', "source: D-261101-bundles"),
        ('measure_from: "backup.yaml#services.app.rto"', "measure: 1 hour"),
    ],
)
def test_quality_other_valid_forms_pass(tmp_path: Path, old: str, new: str) -> None:
    assert quality.check(_repo(tmp_path, ENTRY.replace(old, new))).status is Status.OK


@pytest.mark.parametrize(
    ("old", "new", "rule"),
    [
        ("id: QA-1", "id: QA-2", "id-mismatch"),
        ("statement: When", "note: When", "key-missing"),
        ("attribute: Reliability", "attribute: Speed", "attribute"),
        ("status: enforced", "status: done", "status"),
        ('measure_from: "backup.yaml#services.app.rto"\n', "", "measure"),
        ('measure_from: "backup.yaml#services.app.rto"', "measure: not measured", "measure"),
        ("services.app.rto", "services.other.rto", "measure-from"),
        ("kind: test", "kind: vibes", "check-kind"),
        ("kind: test", "kind: none", "enforced"),
        ("test_restore.py: test_restore", "test_restore.py: test_gone", "enforced-ref"),
        ('source: "AGENTS.md:1"', 'source: "AGENTS.md:99"', "link"),
        ("stories: [US-1]", "stories: [US-9]", "link"),
        ("decisions: [D-261101-bundles]", "decisions: [D-261101-gone]", "link"),
        ("stories: [US-1]", "stories: [{id: US-1}]", "link"),
        ("stories: [US-1]", "stories: US-999", "link"),
        ("decisions: [D-261101-bundles]", "decisions: [{id: D-261101-bundles}]", "link"),
        ("decisions: [D-261101-bundles]", "decisions: D-261101-bundles", "link"),
    ],
)
def test_quality_each_rule_fails(tmp_path: Path, old: str, new: str, rule: str) -> None:
    assert rule in _rules(_repo(tmp_path, ENTRY.replace(old, new)))


@pytest.mark.parametrize(("function", "passes"), [("restore_works", True), ("restore_gone", False)])
def test_quality_shell_function_with_its_file(tmp_path: Path, function: str, *, passes: bool) -> None:
    _put(tmp_path, "tests/restore.sh", "restore_works() {\n  true\n}\n")
    entry = ENTRY.replace("tests/test_restore.py: test_restore", f"tests/restore.sh: {function}")
    assert (quality.check(_repo(tmp_path, entry)).status is Status.OK) is passes


@pytest.mark.parametrize(("last", "passes"), [("2026-11-01", True), ("2026-01-01", False), ("never", False)])
def test_quality_manual_check_age(tmp_path: Path, last: str, *, passes: bool) -> None:
    entry = ENTRY.replace("kind: test", "kind: manual").replace("status: enforced", "status: measured")
    root = _repo(tmp_path, f'{entry}last: "{last}"\n')
    assert ("manual-age" not in _rules(root)) is passes


@pytest.mark.parametrize(
    ("items", "passes"), [("[B-261101-open]", True), ("[B-261101-gone]", False), ("[]", False)]
)
def test_quality_gap_needs_an_item(tmp_path: Path, items: str, *, passes: bool) -> None:
    _put(tmp_path, "docs/backlog/B-261101-open.md", "# Open\n")
    entry = ENTRY.replace("status: enforced", "status: gap")
    assert ("gap-items" not in _rules(_repo(tmp_path, f"{entry}items: {items}\n"))) is passes


def test_quality_duplicate_retired_and_stale_index_fail(tmp_path: Path) -> None:
    again = f"\n## QA-1: Again\n\n```yaml\n{ENTRY}```\n\n## Retired\n\n- QA-1: replaced\n"
    root = _repo(tmp_path, tail=again)
    assert {"duplicate", "retired-reused"} <= _rules(root)
    page = root / "docs" / "quality.md"
    _ = page.write_text(page.read_text(encoding="utf-8").replace("| Back within", "| Old"), encoding="utf-8")
    assert "index" in _rules(root)


def test_quality_opt_in(tmp_path: Path) -> None:
    assert quality.check(tmp_path).status is Status.NOT_APPLICABLE
    _put(tmp_path, "AGENTS.md", "Conformance: quality-requirements\n")
    assert quality.check(tmp_path).status is Status.FAIL


def test_quality_fixtures_and_cli() -> None:
    assert quality.check(FIXTURES / "pass").status is Status.OK
    assert quality.check(FIXTURES / "fail").status is Status.FAIL
    shown = runner.invoke(app, ["quality", "--help"])
    assert "cannot check" in shown.output
