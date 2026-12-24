from pathlib import Path

from dossier import agents, wiring
from dossier.model import Status

FIXTURES = Path(__file__).parent / "fixtures" / "agents"


def _repo(root: Path, **files: str) -> Path:
    for name, text in files.items():
        path = root / name.replace("__", "/")
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_text(text, encoding="utf-8")
    return root


def test_fail_fixture_names_each_finding_with_file_and_line() -> None:
    msg = agents.check(FIXTURES / "fail").message
    assert msg.startswith("3 finding(s): ")
    assert "AGENTS.md:3: dead path `docs/missing.md`" in msg
    assert "AGENTS.md:6: no recipe `just deploy`" in msg
    assert "AGENTS.md:7: missing script `scripts/gone.sh`" in msg


def test_a_script_run_directly_needs_the_executable_bit(tmp_path: Path) -> None:
    text = "```\nscripts/a.sh\nbash scripts/a.sh\n```\nThe helper `scripts/a.sh` is sourced.\n"
    result = agents.check(_repo(tmp_path, **{"AGENTS.md": text, "scripts__a.sh": "true\n"}))
    assert result.message == "1 finding(s): AGENTS.md:2: script `scripts/a.sh` is not executable"


def test_names_of_another_repo_and_examples_are_not_findings(tmp_path: Path) -> None:
    text = (
        "Run `just repos-ship` from the HQ checkout; `just repos-ship` lands it.\n"
        "Quoted `just x-y` names, `origin/main`, `owner/repo`, `text/html`, `docs/YYMMDD-slug.md`.\n"
    )
    result = agents.check(_repo(tmp_path, **{"AGENTS.md": text, "justfile": "a:\n", "docs__b.md": "b\n"}))
    assert result.status is Status.OK, result.message


def test_another_gate_command_in_a_nested_file_is_a_warning(tmp_path: Path) -> None:
    repo = _repo(
        tmp_path,
        **{
            "AGENTS.md": "## Gate\n\n```bash\njust q-check\n```\n\nTest layers: unit\n",
            "web__AGENTS.md": "- Gate: `just web-check`\n- **Test layers:** unit\n",
            "justfile": "q-check:\nweb-check:\n",
        },
    )
    result = agents.check(repo)
    assert result.status is Status.OK
    assert (
        "1 warning(s): web/AGENTS.md:1: gate `just web-check` differs from `just q-check`" in result.message
    )


def test_clones_and_ignored_folders_are_not_read(tmp_path: Path) -> None:
    bad = "`just nothing`\n"
    repo = _repo(
        tmp_path,
        **{"AGENTS.md": "ok\n", ".gitignore": "out/\n", "out__AGENTS.md": bad, "sub__AGENTS.md": bad},
    )
    _ = _repo(repo, **{"sub__.git": "gitdir: elsewhere\n"})
    assert [p.relative_to(repo).as_posix() for p in agents.agent_files(repo)] == ["AGENTS.md"]


def test_no_agent_file_is_unknown_unless_exempt(tmp_path: Path) -> None:
    assert agents.check(tmp_path).status is Status.UNKNOWN
    config = "schema: 1\nkind: cli\nparts:\n  agents: {exempt: no agents work here}\n"
    assert agents.check(_repo(tmp_path, **{"dossier.yaml": config})).status is Status.NOT_APPLICABLE


def test_recipe_names_cover_imports_modules_aliases_and_defaults(tmp_path: Path) -> None:
    repo = _repo(
        tmp_path,
        **{
            "justfile": 'import "more.just"\nmod web\nalias b := build\nx := "1"\n',
            "more.just": 'build target="a" *args:\n@quiet:\n',
        },
    )
    assert wiring.recipe_names(repo) == {"web", "b", "build", "quiet"}
