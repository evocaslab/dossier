"""A check that was skipped, or has nothing to apply to, is visible in every output and never a pass."""

from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from typer.testing import CliRunner

from dossier.checks import CHECKS
from dossier.cli import app
from dossier.model import as_list, as_map, parse_json

runner = CliRunner()

INTERNAL = "schema: 1\nkind: library\nprofile: internal\nparts: {}\n"
EXEMPT_AGENTS = "schema: 1\nkind: cli\nparts:\n  agents:\n    exempt: no agents work here\n"


def _obj(value: object) -> dict[str, object]:
    mapping = as_map(value)
    assert mapping is not None
    return {str(k): v for k, v in mapping.items()}


def _records(output: str) -> list[dict[str, object]]:
    schema = Path(__file__).parent / "fixtures" / "schema" / "check-result-1.schema.json"
    validator = Draft202012Validator(_obj(parse_json(schema.read_text(encoding="utf-8"))))
    records = [_obj(parse_json(line)) for line in output.splitlines()]
    for record in records:
        validator.validate(record)  # pyright: ignore[reportUnknownMemberType]
    return records


def test_skipped_check_has_an_info_record_with_the_reason(tmp_path: Path) -> None:
    args = ["check", "--root", str(tmp_path), "--skip", "boundaries", "--skip", "links"]
    records = _records(runner.invoke(app, [*args, "--format", "check-result"]).stdout)

    assert sorted(str(r["check"]) for r in records) == sorted(CHECKS)
    by_check = {str(r["check"]): r for r in records}
    for name in ("boundaries", "links"):
        assert by_check[name]["outcome"] == "info"
        assert by_check[name]["evidence"] == "not run (--skip)"


def test_skipped_check_is_listed_in_json(tmp_path: Path) -> None:
    args = ["check", "--root", str(tmp_path), "--skip", "boundaries", "--json"]
    data = _obj(parse_json(runner.invoke(app, args).stdout))

    assert data["skipped"] == [{"check": "boundaries", "reason": "not run (--skip)"}]


def test_summary_line_counts_what_did_not_run(tmp_path: Path) -> None:
    args = ["check", "--root", str(tmp_path), "--skip", "boundaries", "--skip", "links"]
    lines = runner.invoke(app, args).output.strip().splitlines()

    assert "skip    boundaries: not run (--skip)" in lines
    assert "skip    links: not run (--skip)" in lines
    states = [line.split()[0] for line in lines[:-1]]
    ok, failed, unknown, na = (states.count(s) for s in ("ok", "fail", "unknown", "n-a"))
    assert lines[-1] == f"summary: {ok} ok, {failed} fail, {unknown} unknown, {na} n-a, 2 not run"
    assert na > 0


@pytest.mark.parametrize(
    ("name", "config", "reason"),
    [
        ("quality", None, "not opted in"),
        ("drift", None, "no pages declare rests_on:"),
        ("claims", None, "no tool badges claimed"),
        ("registry", None, "no publishable package"),
        ("agents", EXEMPT_AGENTS, "exempts the agents part: no agents work here"),
        ("decisions", INTERNAL, "optional in the internal profile"),
        ("stories", INTERNAL, "optional in the internal profile"),
        ("contracts", INTERNAL, "optional in the internal profile"),
    ],
)
def test_check_with_nothing_to_apply_to_is_not_a_pass(
    name: str, config: str | None, reason: str, tmp_path: Path
) -> None:
    if config is not None:
        _ = (tmp_path / "dossier.yaml").write_text(config, encoding="utf-8")
    args = ["check", name, "--root", str(tmp_path)]

    text = runner.invoke(app, args)
    assert text.exit_code == 0, text.output
    assert text.output.startswith(f"n-a     {name}: ")
    assert reason in text.output
    assert "0 ok, 0 fail, 0 unknown, 1 n-a, 0 not run" in text.output

    result = runner.invoke(app, [*args, "--format", "check-result"])
    [record] = _records(result.stdout)
    assert record["outcome"] == "n-a"
    assert reason in str(record["evidence"])

    data = _obj(parse_json(runner.invoke(app, [*args, "--json"]).stdout))
    rows = as_list(data["results"])
    assert rows is not None
    assert _obj(rows[0])["status"] == "n-a"
