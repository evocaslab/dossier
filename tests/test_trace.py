"""Tests for `dossier index` and `dossier trace`."""

import json
import subprocess
from pathlib import Path

from jsonschema import Draft202012Validator

from cli_helper import as_list, as_map, parse_json, run_cli

STORIES_DOC = """# User stories

## Index

| Id | Goal | Actor | Status |
| --- | --- | --- | --- |
| US-1 | first goal | user | built |
| US-2 | second goal | user | planned |
| US-3 | third goal | user | planned |

## US-1: first goal

```yaml
schema: 1
id: US-1
actor: user
goal: first goal
status: built
accept:
  - gwt: Given a, when b, then c.
    test: test_one
```

## US-2: second goal

```yaml
schema: 1
id: US-2
actor: user
goal: second goal
status: planned
accept:
  - gwt: Given x, when y, then z.
```

## US-3: third goal

```yaml
schema: 1
id: US-3
actor: user
goal: third goal
status: planned
accept:
  - gwt: Given p, when q, then r.
```

## Retired

- US-99: superseded by US-1
"""

FEATURES_DOC = """schema: 1
features:
  - id: f.alpha
    name: Alpha
    summary: Alpha feature
    status: built
    public: true
    usecases:
      - US-1
"""


def _obj(value: object) -> dict[str, object]:
    mapping = as_map(value)
    assert mapping is not None
    return {str(k): v for k, v in mapping.items()}


def _rows(value: object) -> list[dict[str, object]]:
    items = as_list(value)
    assert items is not None
    return [_obj(item) for item in items]


def _seed_repo(root: Path) -> None:
    docs = root / "docs"
    docs.mkdir(parents=True, exist_ok=True)
    _ = (docs / "user-stories.md").write_text(STORIES_DOC, encoding="utf-8")
    _ = (docs / "features.yaml").write_text(FEATURES_DOC, encoding="utf-8")


def _git(root: Path, *args: str) -> None:
    done = subprocess.run(  # noqa: S603 - fixed git argv in test
        ["git", *args],  # noqa: S607
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr or done.stdout


def test_index_lists_stories_retired_and_features_with_file_and_line(tmp_path: Path) -> None:
    empty = run_cli("index", "--root", str(tmp_path), "--json")
    assert empty.exit_code == 0, empty.output
    empty_data = _obj(parse_json(empty.stdout))
    assert empty_data["stories"] == []
    assert empty_data["retired"] == []
    assert empty_data["features"] == []

    _seed_repo(tmp_path)
    res = run_cli("index", "--root", str(tmp_path), "--json")
    assert res.exit_code == 0, res.output
    data = _obj(parse_json(res.stdout))

    stories = _rows(data["stories"])
    assert [(s["id"], s["status"], s["file"]) for s in stories] == [
        ("US-1", "built", "docs/user-stories.md"),
        ("US-2", "planned", "docs/user-stories.md"),
        ("US-3", "planned", "docs/user-stories.md"),
    ]
    assert all(isinstance(s["line"], int) and s["line"] > 0 for s in stories)

    retired = _rows(data["retired"])
    assert [(r["id"], r["file"]) for r in retired] == [("US-99", "docs/user-stories.md")]
    assert isinstance(retired[0]["line"], int)
    assert retired[0]["line"] > 0

    features = _rows(data["features"])
    assert [(f["id"], f["status"], f["file"], f["line"]) for f in features] == [
        ("f.alpha", "built", "docs/features.yaml", 3),
    ]

    text = run_cli("index", "--root", str(tmp_path))
    assert text.exit_code == 0
    assert "US-1" in text.stdout
    assert "US-99" in text.stdout
    assert "f.alpha" in text.stdout


def test_trace_unknown_retired_and_valid_ids(tmp_path: Path) -> None:
    _seed_repo(tmp_path)
    items_file = tmp_path / "items.json"
    _ = items_file.write_text(
        json.dumps(
            [
                {"id": "I-1", "affects": ["US-999"], "feature": "f.missing", "open": True},
                {"id": "I-2", "affects": ["US-99"], "feature": None, "open": True},
                {"id": "I-3", "affects": ["US-1"], "feature": "f.alpha", "open": True},
            ]
        ),
        encoding="utf-8",
    )

    text = run_cli("trace", "--items", str(items_file), "--root", str(tmp_path))
    assert text.exit_code == 1, text.output
    lines = text.stdout.splitlines()
    assert any(line.startswith("fail    trace: I-1:") and "US-999" in line for line in lines)
    assert any(line.startswith("ok      trace: I-2: warning: retired story US-99") for line in lines)
    assert any(line.startswith("ok      trace: I-3: valid (US-1, f.alpha)") for line in lines)

    as_json = run_cli("trace", "--items", str(items_file), "--root", str(tmp_path), "--json")
    assert as_json.exit_code == 1
    payload = _obj(parse_json(as_json.stdout))
    assert payload["exit_code"] == 1
    results = _rows(payload["results"])
    assert [r["status"] for r in results] == ["fail", "ok", "ok"]
    assert "warning:" in str(results[1]["message"])

    cr = run_cli(
        "trace",
        "--items",
        str(items_file),
        "--root",
        str(tmp_path),
        "--format",
        "check-result",
    )
    assert cr.exit_code == 1
    schema = Path(__file__).parent / "fixtures" / "schema" / "check-result-1.schema.json"
    validator = Draft202012Validator(_obj(parse_json(schema.read_text(encoding="utf-8"))))
    records = [_obj(parse_json(line)) for line in cr.stdout.splitlines()]
    for record in records:
        validator.validate(record)  # pyright: ignore[reportUnknownMemberType]
    assert [r["outcome"] for r in records] == ["fail", "fail", "pass", "pass"]

    # Warnings only -> exit 0
    warn_only = tmp_path / "warn_only.json"
    _ = warn_only.write_text(
        json.dumps([{"id": "I-2", "affects": ["US-99"], "feature": None, "open": True}]),
        encoding="utf-8",
    )
    assert run_cli("trace", "--items", str(warn_only), "--root", str(tmp_path)).exit_code == 0


def test_trace_diff_warns_unless_story_unchanged_trailer(tmp_path: Path) -> None:
    _seed_repo(tmp_path)
    _git(tmp_path, "init")
    _git(tmp_path, "config", "user.email", "test@example.com")
    _git(tmp_path, "config", "user.name", "Test User")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "init stories")

    stories_path = tmp_path / "docs" / "user-stories.md"
    updated = stories_path.read_text(encoding="utf-8").replace("second goal", "second goal updated")
    _ = stories_path.write_text(updated, encoding="utf-8")
    _git(tmp_path, "add", "docs/user-stories.md")
    _git(tmp_path, "commit", "-m", "touch US-2 without trailer")

    items_file = tmp_path / "items.json"
    _ = items_file.write_text(
        json.dumps([{"id": "I-1", "affects": ["US-3"], "feature": None, "open": True}]),
        encoding="utf-8",
    )

    no_trailer = run_cli(
        "trace",
        "--items",
        str(items_file),
        "--root",
        str(tmp_path),
        "--diff",
        "HEAD~1..HEAD",
    )
    assert no_trailer.exit_code == 0, no_trailer.output
    assert "warning: affected story US-3 unchanged" in no_trailer.stdout

    updated_again = stories_path.read_text(encoding="utf-8").replace(
        "second goal updated", "second goal updated again"
    )
    _ = stories_path.write_text(updated_again, encoding="utf-8")
    _git(tmp_path, "add", "docs/user-stories.md")
    _git(
        tmp_path,
        "commit",
        "-m",
        "touch US-2 with trailer\n\nStory-unchanged: US-3",
    )

    with_trailer = run_cli(
        "trace",
        "--items",
        str(items_file),
        "--root",
        str(tmp_path),
        "--diff",
        "HEAD~1..HEAD",
    )
    assert with_trailer.exit_code == 0, with_trailer.output
    assert "warning:" not in with_trailer.stdout
    assert "ok      trace: I-1: valid (US-3)" in with_trailer.stdout


def test_trace_diff_from_a_subfolder_root_and_an_appended_story(tmp_path: Path) -> None:
    root = tmp_path / "sub"
    _seed_repo(root)
    stories_path = root / "docs" / "user-stories.md"
    before = STORIES_DOC.split("## Retired", maxsplit=1)[0].rstrip() + "\n"
    _ = stories_path.write_text(before, encoding="utf-8")
    _git(tmp_path, "init")
    _git(tmp_path, "config", "user.email", "test@example.com")
    _git(tmp_path, "config", "user.name", "Test User")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "init stories")
    _ = stories_path.write_text(before + "\n## US-4: fourth goal\n", encoding="utf-8")
    _git(tmp_path, "commit", "-am", "append US-4")

    items_file = tmp_path / "items.json"
    _ = items_file.write_text(json.dumps([{"id": "I-1", "affects": ["US-3"]}]), encoding="utf-8")
    args = ("trace", "--items", str(items_file), "--root", str(root), "--diff")

    appended = run_cli(*args, "HEAD~1..HEAD")
    assert appended.exit_code == 0, appended.output
    assert "warning: affected story US-3 unchanged" in appended.stdout

    single_revision = run_cli(*args, "HEAD")
    assert single_revision.exit_code == 2, single_revision.output
    assert "expected BASE..HEAD" in single_revision.stdout


def test_trace_unknown_errors_exit_2(tmp_path: Path) -> None:
    missing_items = run_cli(
        "trace",
        "--items",
        str(tmp_path / "missing.json"),
        "--root",
        str(tmp_path),
    )
    assert missing_items.exit_code == 2

    items_file = tmp_path / "items.json"
    _ = items_file.write_text("[]", encoding="utf-8")
    no_stories = run_cli("trace", "--items", str(items_file), "--root", str(tmp_path))
    assert no_stories.exit_code == 2

    _seed_repo(tmp_path)
    bad_opt = run_cli(
        "trace",
        "--items",
        str(items_file),
        "--root",
        str(tmp_path),
        "--diff",
        "--exec=echo",
    )
    assert bad_opt.exit_code == 2

    both = run_cli(
        "trace",
        "--items",
        str(items_file),
        "--root",
        str(tmp_path),
        "--json",
        "--format",
        "check-result",
    )
    assert both.exit_code == 2


def test_trace_invalid_items_json_exits_2(tmp_path: Path) -> None:
    items_file = tmp_path / "items.json"
    _ = items_file.write_text("{invalid", encoding="utf-8")
    res = run_cli("trace", "--items", str(items_file), "--root", str(tmp_path))
    assert res.exit_code == 2
    assert "unknown trace: invalid items JSON" in res.stdout


def test_trace_broken_features_file_exits_2(tmp_path: Path) -> None:
    _seed_repo(tmp_path)
    _ = (tmp_path / "docs" / "features.yaml").write_text("schema: 2\nfeatures: []\n", encoding="utf-8")
    items_file = tmp_path / "items.json"
    _ = items_file.write_text("[]", encoding="utf-8")
    res = run_cli("trace", "--items", str(items_file), "--root", str(tmp_path))
    assert res.exit_code == 2, res.output
    assert "unknown trace:" in res.stdout
    assert "features" in res.stdout


def test_trace_diff_that_git_cannot_read_exits_2(tmp_path: Path) -> None:
    _seed_repo(tmp_path)
    items_file = tmp_path / "items.json"
    _ = items_file.write_text("[]", encoding="utf-8")
    args = ("trace", "--items", str(items_file), "--root", str(tmp_path), "--diff", "missing..HEAD")

    no_repository = run_cli(*args)
    assert no_repository.exit_code == 2, no_repository.output
    assert "unknown trace:" in no_repository.stdout

    _git(tmp_path, "init")
    _git(tmp_path, "config", "user.email", "test@example.com")
    _git(tmp_path, "config", "user.name", "Test User")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "init stories")
    unknown_revision = run_cli(*args)
    assert unknown_revision.exit_code == 2, unknown_revision.output
    assert "unknown trace:" in unknown_revision.stdout


def test_trace_diff_rejects_option_in_right_endpoint(tmp_path: Path) -> None:
    _seed_repo(tmp_path)
    items_file = tmp_path / "items.json"
    _ = items_file.write_text("[]", encoding="utf-8")
    for diff_range in ("HEAD..--exec=echo", "HEAD...--exec=echo"):
        res = run_cli(
            "trace",
            "--items",
            str(items_file),
            "--root",
            str(tmp_path),
            "--diff",
            diff_range,
        )
        assert res.exit_code == 2, res.output
        assert "must not start with '-'" in res.stdout
