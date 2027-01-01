from pathlib import Path

import pytest

from cli_helper import check_one, run_cli

START = "<!-- dossier:masthead:start -->"
END = "<!-- dossier:masthead:end -->"

HOOK = """repos:
- repo: https://github.com/evocaslab/dossier
  rev: abc
  hooks:
  - id: dossier
- repo: local
  hooks:
  - id: dev-flow
    entry: tierline check
"""


def _files(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_text(text, encoding="utf-8")
    return root


def _workflow(run: str, on: str = "[push]", extra: str = "") -> str:
    return f"on: {on}\njobs:\n  a:\n    steps:\n    - run: {run}\n{extra}"


def _is_wired(root: Path, tool: str) -> bool:
    _ = _files(
        root,
        {
            "dossier.yaml": (
                f"schema: 1\nkind: cli\nparts: {{}}\nmasthead:\n  logo: x.svg\n  uses: [{tool}]\n"
            ),
            "README.md": f"# x\n\n{START}\n{END}\n",
        },
    )
    result = run_cli("masthead", "--write", "--root", str(root))
    # "Not wired" is this refusal only: a crash or a broken file also exits non-zero.
    assert result.exit_code == 0 or "runs its check" in result.output, result.output
    return result.exit_code == 0


def test_published_and_local_hooks_are_wiring(tmp_path: Path) -> None:
    root = _files(tmp_path, {".pre-commit-config.yaml": HOOK})
    assert _is_wired(root, "dossier")
    assert _is_wired(root, "tierline")
    assert not _is_wired(root, "ommascore")


@pytest.mark.parametrize(
    "run",
    [
        "tierline check .",
        "pipx run --spec evocaslab-tierline==1.0 tierline check .",
        "cargo run --locked -p evocaslab-tierline -- check .",
        "uvx --from x dossier check . | ommascore verdict",
    ],
)
def test_workflow_commands_are_wiring(tmp_path: Path, run: str) -> None:
    root = _files(tmp_path, {".github/workflows/ci.yml": _workflow(run)})
    tool = "dossier" if "dossier" in run else "tierline"
    assert _is_wired(root, tool)


def test_recipes_called_by_a_workflow_are_followed(tmp_path: Path) -> None:
    files = {
        ".github/workflows/ci.yml": _workflow("just q-check"),
        "justfile": "import 'just/q.just'\n",
        "just/q.just": (
            "q-check: q-a\n    just q-b\n\nq-a:\n    uv run dossier check\n\nq-b:\n    svgward check x.svg\n"
        ),
    }
    root = _files(tmp_path, files)
    assert _is_wired(root, "dossier")
    assert _is_wired(root, "svgward")
    assert not _is_wired(root, "tierline")


def _local_hook(fields: str) -> str:
    return f"repos:\n- repo: local\n  hooks:\n  - {{id: t, {fields}}}\n"


@pytest.mark.parametrize(
    "files",
    [
        {".github/workflows/ci.yml": _workflow("tierline check || true")},
        {".github/workflows/ci.yml": _workflow("tierline check --warn")},
        {".github/workflows/ci.yml": _workflow("tierline init")},
        {".github/workflows/ci.yml": _workflow("echo tierline check")},
        {".github/workflows/ci.yml": _workflow("tierline check", on="[workflow_dispatch]")},
        {".github/workflows/ci.yml": _workflow("tierline check", extra="      continue-on-error: true\n")},
        {"justfile": "q-manual:\n    ommascore verdict\n"},
        {".pre-commit-config.yaml": _local_hook("entry: tierline backlog-files")},
        {".pre-commit-config.yaml": _local_hook("entry: tierline check, stages: [manual]")},
    ],
)
def test_what_does_not_run_a_check_is_no_wiring(tmp_path: Path, files: dict[str, str]) -> None:
    tool = "ommascore" if "ommascore" in str(files) else "tierline"
    assert not _is_wired(_files(tmp_path, files), tool)


@pytest.mark.parametrize(
    "files",
    [
        {".github/workflows/ci.yml": _workflow("tierline check || :")},
        {".github/workflows/ci.yml": _workflow("tierline check || echo failed")},
        {".github/workflows/ci.yml": _workflow("tierline check", extra="      if: ${{ false }}\n")},
        {".github/workflows/ci.yml": _workflow("tierline check", extra="      if: 'false'\n")},
        {".github/workflows/ci.yml": _workflow("\"echo 'start; tierline check; end'\"")},
        {".github/workflows/ci.yml": "on: true\njobs: {}\n"},
        {
            "justfile": "q-check:\n    -tierline check\n",
            ".github/workflows/ci.yml": _workflow("just q-check"),
        },
        {
            "justfile": "q-check:\n    @-tierline check\n",
            ".github/workflows/ci.yml": _workflow("just q-check"),
        },
        {
            ".pre-commit-config.yaml": "default_stages: [manual]\n" + _local_hook("entry: tierline check"),
        },
        {
            "justfile": "q-check:\n    dossier registry --write\n",
            ".github/workflows/ci.yml": _workflow("just q-check"),
        },
    ],
)
def test_swallowed_disabled_or_unrun_checkers_are_no_wiring(tmp_path: Path, files: dict[str, str]) -> None:
    tool = "dossier" if "dossier" in str(files) else "tierline"
    assert not _is_wired(_files(tmp_path, files), tool)


def test_a_justfile_that_is_never_imported_is_not_followed(tmp_path: Path) -> None:
    files = {
        "justfile": "q-check:\n    tierline check\n",
        ".github/workflows/ci.yml": _workflow("just q-check"),
        "just/other.just": "q-check:\n    ommascore verdict\n",
    }
    root = _files(tmp_path, files)
    assert _is_wired(root, "tierline")
    assert not _is_wired(root, "ommascore")


def test_a_comment_after_a_real_check_does_not_disqualify_it(tmp_path: Path) -> None:
    files = {
        "justfile": "q-check:\n    tierline check # --warn is off\n",
        ".github/workflows/ci.yml": _workflow("just q-check"),
    }
    assert _is_wired(_files(tmp_path, files), "tierline")


@pytest.mark.parametrize(
    "files",
    [
        {".github/workflows/ci.yml": _workflow("uv run --project tools dossier check")},
        {
            ".github/workflows/ci.yml": _workflow("just q-check"),
            "justfile": 'q-check flag="":\n    tierline check\n',
        },
        {
            ".github/workflows/ci.yml": _workflow("just q-check"),
            "justfile": "q-check:\n    tierline \\\n      check\n",
        },
        {
            ".github/workflows/ci.yml": _workflow("just q-check"),
            "justfile": "q-check: q-a\nq-a:\n    tierline check\n",
        },
    ],
)
def test_forms_the_parser_missed_are_wiring(tmp_path: Path, files: dict[str, str]) -> None:
    tool = "dossier" if "dossier" in str(files) else "tierline"
    assert _is_wired(_files(tmp_path, files), tool)


def _repo(root: Path, uses: str, extra: dict[str, str] | None = None) -> Path:
    files = {
        "dossier.yaml": f"schema: 1\nkind: cli\nparts: {{}}\nmasthead:\n  logo: x.svg\n  uses: {uses}\n",
        "README.md": f"# x\n\n{START}\n{END}\n",
        ".pre-commit-config.yaml": HOOK,
    }
    return _files(root, files | (extra or {}))


def test_a_wired_uses_badge_is_written_and_passes(tmp_path: Path) -> None:
    root = _repo(tmp_path, "[dossier, tierline]")
    assert check_one("claims", root)[0] == "fail"
    assert run_cli("masthead", "--write", "--root", str(root)).exit_code == 0
    text = (root / "README.md").read_text(encoding="utf-8")
    assert "![uses tierline](https://img.shields.io/badge/uses-tierline-2b5b84)" in text
    assert check_one("claims", root)[0] == "ok"


def test_an_unwired_uses_badge_is_refused(tmp_path: Path) -> None:
    root = _repo(tmp_path, "[ommascore]")
    status, msg, _ = check_one("claims", root)
    assert status == "fail", msg
    assert "ommascore" in msg
    assert run_cli("masthead", "--write", "--root", str(root)).exit_code != 0


def test_the_ommascore_badge_is_its_own_image(tmp_path: Path) -> None:
    ci = {".github/workflows/ci.yml": _workflow("dossier check | ommascore verdict")}
    root = _repo(tmp_path, "[ommascore]", ci)
    assert run_cli("masthead", "--write", "--root", str(root)).exit_code == 0
    assert "brand/badges/uses-ommascore.svg" in (root / "README.md").read_text(encoding="utf-8")


def test_a_repo_without_uses_claims_nothing(tmp_path: Path) -> None:
    assert check_one("claims", tmp_path)[0] == "n-a"
