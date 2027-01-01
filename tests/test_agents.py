from pathlib import Path

from cli_helper import check_one

FIXTURES = Path(__file__).parent / "fixtures" / "agents"


def _repo(root: Path, **files: str) -> Path:
    for name, text in files.items():
        path = root / name.replace("__", "/")
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_text(text, encoding="utf-8")
    return root


def test_fail_fixture_names_each_finding_with_file_and_line() -> None:
    status, msg, _ = check_one("agents", FIXTURES / "fail")
    assert status == "fail", msg
    assert msg.startswith("3 finding(s): ")
    assert "AGENTS.md:3: dead path `docs/missing.md`" in msg
    assert "AGENTS.md:6: no recipe `just deploy`" in msg
    assert "AGENTS.md:7: missing script `scripts/gone.sh`" in msg


def test_a_script_run_directly_needs_the_executable_bit(tmp_path: Path) -> None:
    text = "```\nscripts/a.sh\nbash scripts/a.sh\n```\nThe helper `scripts/a.sh` is sourced.\n"
    status, msg, _ = check_one("agents", _repo(tmp_path, **{"AGENTS.md": text, "scripts__a.sh": "true\n"}))
    assert status == "fail", msg
    assert msg == "1 finding(s): AGENTS.md:2: script `scripts/a.sh` is not executable"


def test_names_of_another_repo_and_examples_are_not_findings(tmp_path: Path) -> None:
    text = (
        "Run `just repos-ship` from the HQ checkout; `just repos-ship` lands it.\n"
        "Quoted `just x-y` names, `origin/main`, `owner/repo`, `text/html`, `docs/YYMMDD-slug.md`.\n"
    )
    status, msg, _ = check_one(
        "agents", _repo(tmp_path, **{"AGENTS.md": text, "justfile": "a:\n", "docs__b.md": "b\n"})
    )
    assert status == "ok", msg


def test_agents_keep_commands_inside_long_fences(tmp_path: Path) -> None:
    repo = _repo(tmp_path, **{"AGENTS.md": "````sh\n~~~\njust missing\n````\n", "justfile": "build:\n"})
    assert "AGENTS.md:3: no recipe `just missing`" in check_one("agents", repo)[1]


def test_agents_ignore_example_rules_inside_long_fences(tmp_path: Path) -> None:
    repo = _repo(
        tmp_path,
        **{
            "AGENTS.md": "Test layers: unit\n",
            "web__AGENTS.md": "````md\n```\nTest layers: fake\n````\nTest layers: unit\n",
        },
    )
    status, msg, _ = check_one("agents", repo)
    assert status == "ok", msg
    assert "warning" not in msg


def test_another_gate_command_in_a_nested_file_is_a_warning(tmp_path: Path) -> None:
    repo = _repo(
        tmp_path,
        **{
            "AGENTS.md": "## Gate\n\n```bash\njust q-check\n```\n\nTest layers: unit\n",
            "web__AGENTS.md": "- Gate: `just web-check`\n- **Test layers:** unit\n",
            "justfile": "q-check:\nweb-check:\n",
        },
    )
    status, msg, _ = check_one("agents", repo)
    assert status == "ok", msg
    assert "1 warning(s): web/AGENTS.md:1: gate `just web-check` differs from `just q-check`" in msg


def test_clones_and_ignored_folders_are_not_read(tmp_path: Path) -> None:
    bad = "`just nothing`\n"
    repo = _repo(
        tmp_path,
        **{"AGENTS.md": "ok\n", ".gitignore": "out/\n", "out__AGENTS.md": bad, "sub__AGENTS.md": bad},
    )
    _ = _repo(repo, **{"sub__.git": "gitdir: elsewhere\n"})
    status, msg, _ = check_one("agents", repo)
    assert status == "ok", msg
    assert msg == "what 1 agent file(s) name exists"


def test_no_agent_file_is_unknown_unless_exempt(tmp_path: Path) -> None:
    assert check_one("agents", tmp_path)[0] == "unknown"
    config = "schema: 1\nkind: cli\nparts:\n  agents: {exempt: no agents work here}\n"
    assert check_one("agents", _repo(tmp_path, **{"dossier.yaml": config}))[0] == "n-a"


def test_recipe_names_cover_imports_modules_aliases_and_defaults(tmp_path: Path) -> None:
    repo = _repo(
        tmp_path,
        **{
            "AGENTS.md": "Run `just web`, `just b`, `just build`, `just quiet`.\n",
            "justfile": 'import "more.just"\nmod web\nalias b := build\nx := "1"\n',
            "more.just": 'build target="a" *args:\n@quiet:\n',
        },
    )
    status, msg, _ = check_one("agents", repo)
    assert status == "ok", msg
