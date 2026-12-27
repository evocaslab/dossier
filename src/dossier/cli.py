"""Typer entry point for dossier."""

import contextlib
import json
import sys
from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer
import yaml

from dossier import NAME, PACKAGE, __version__, config, fix, masthead, readme, registry, scaffold
from dossier.checks import CHECKS
from dossier.checks import run as run_check
from dossier.model import Result, Status, as_map, exit_code, parse_yaml
from dossier.quality import PAGE as QUALITY_PAGE
from dossier.quality import check as check_quality
from dossier.quality import write as write_quality
from dossier.quickstart import run as run_quickstart

JSON_SCHEMA_VERSION = 1
SKIP_REASON = "not run (--skip)"
ROOT_DEFAULT = Path()
app = typer.Typer(no_args_is_help=True, add_completion=False, help="Check that a repo carries its dossier.")


class CheckFormat(StrEnum):
    """Alternate output formats for check."""

    CHECK_RESULT = "check-result"


def _version(value: bool) -> None:  # noqa: FBT001
    if value:
        schemas = f"{config.FILE_NAME} schema {config.SCHEMA}, json schema {JSON_SCHEMA_VERSION}"
        typer.echo(f"{NAME} {__version__} ({PACKAGE}; {schemas})")
        raise typer.Exit


@app.callback()
def main(
    *,
    version: Annotated[
        bool,
        typer.Option(
            "--version", callback=_version, is_eager=True, help="Print name, version, package and schemas."
        ),
    ] = False,
) -> None:
    """Check that a repo carries its dossier."""
    _ = version


def _render_json(root: Path, results: list[Result], skipped: list[str], code: int) -> str:
    return json.dumps(
        {
            "schema_version": JSON_SCHEMA_VERSION,
            "tool": NAME,
            "version": __version__,
            "root": str(root),
            "exit_code": code,
            "results": [{"check": r.check, "status": r.status.value, "message": r.message} for r in results],
            "skipped": [{"check": name, "reason": SKIP_REASON} for name in skipped],
        },
        indent=2,
    )


def _check_subject(root: Path) -> str:
    fallback = root.name or str(root)
    path = root / config.FILE_NAME
    try:
        if not path.is_file():
            return fallback
        data = as_map(parse_yaml(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeError, yaml.YAMLError):
        return fallback
    section = as_map(data.get("masthead")) if data is not None else None
    repo = section.get("repo") if section is not None else None
    return repo if isinstance(repo, str) and repo.strip() else fallback


def _record(subject: str, check: str, outcome: str, evidence: str) -> dict[str, object]:
    return {
        "subject": subject,
        "check": check,
        "checker": f"{NAME} {__version__}",
        "outcome": outcome,
        "evidence": evidence,
        "confidence": 0 if outcome == Status.UNKNOWN.value else 100,
        "weight": 50,
    }


def _write_check_results(root: Path, results: list[Result], skipped: list[str]) -> None:
    subject = _check_subject(root)
    for result in results:
        outcome = "pass" if result.status is Status.OK else result.status.value
        base = _record(subject, result.check, outcome, result.message)
        if result.status is not Status.FAIL or not result.findings:
            typer.echo(json.dumps(base))
            continue
        for finding in result.findings:
            record = {
                **base,
                "check": f"{result.check}.{finding.rule}",
                "evidence": finding.message,
                "part": {"kind": "file", "id": finding.part},
            }
            typer.echo(json.dumps(record))
    # Left out by an option: `info`, so the set says what was not run and no number changes.
    for name in skipped:
        typer.echo(json.dumps(_record(subject, name, "info", SKIP_REASON)))


def _summary(results: list[Result], skipped: list[str]) -> str:
    counts = [f"{sum(r.status is status for r in results)} {status.value}" for status in Status]
    return f"summary: {', '.join(counts)}, {len(skipped)} not run"


def _report(  # noqa: PLR0913 (the parts of one report)
    root: Path,
    results: list[Result],
    skipped: list[str],
    code: int,
    *,
    as_json: bool,
    output_format: CheckFormat | None,
) -> None:
    if as_json:
        typer.echo(_render_json(root, results, skipped, code))
    elif output_format is CheckFormat.CHECK_RESULT:
        _write_check_results(root, results, skipped)
    else:
        for r in results:
            typer.echo(r.line())
        for n in skipped:
            typer.echo(f"skip    {n}: {SKIP_REASON}")
        typer.echo(_summary(results, skipped))


def _apply_fixes(root: Path, selected: list[str]) -> None:
    for change in fix.plan(root, selected):
        try:
            fix.write(change)
        except OSError as exc:
            typer.echo(f"not fixed {change.name}: {exc}", err=True)
        else:
            typer.echo(f"fixed {change.name} ({', '.join(change.checks)})", err=True)


@app.command()
def check(  # noqa: PLR0913 (one keyword per CLI option)
    name: Annotated[
        str | None, typer.Argument(help=f"One check ({', '.join(CHECKS)}); default: all.")
    ] = None,
    *,
    root: Annotated[Path, typer.Option(exists=True, file_okay=False, help="Repo root.")] = ROOT_DEFAULT,
    as_json: Annotated[bool, typer.Option("--json", help="Machine-readable output.")] = False,
    output_format: Annotated[
        CheckFormat | None, typer.Option("--format", help="Write check-result/1 JSON Lines.")
    ] = None,
    skip: Annotated[
        list[str] | None, typer.Option("--skip", help="Do not run this check (repeatable).")
    ] = None,
    apply: Annotated[
        bool, typer.Option("--fix", help="Write the safe fixes, then check the result.")
    ] = False,
    diff: Annotated[
        bool,
        typer.Option(
            "--diff", help="Print the safe fixes as a patch, write nothing; the report goes to stderr."
        ),
    ] = False,
) -> None:
    """Run the checks: a line each (ok, fail, unknown, n-a), a summary. Exit 0 ok, 1 a fail, 2 an unknown."""
    if apply and diff:
        msg = "--fix cannot be used with --diff"
        raise typer.BadParameter(msg, param_hint="--diff")
    if as_json and output_format is not None:
        msg = "--format cannot be used with --json"
        raise typer.BadParameter(msg, param_hint="--format")
    if name is not None and name not in CHECKS:
        msg = f"unknown check '{name}'; choose from {', '.join(CHECKS)}"
        raise typer.BadParameter(msg, param_hint="NAME")
    skipped = set(skip or ())
    if unknown_names := sorted(skipped - set(CHECKS)):
        msg = f"unknown check '{unknown_names[0]}'; choose from {', '.join(CHECKS)}"
        raise typer.BadParameter(msg, param_hint="--skip")
    if name in skipped:
        msg = f"'{name}' is both named and skipped"
        raise typer.BadParameter(msg, param_hint="--skip")
    selected = [n for n in ([name] if name else CHECKS) if n not in skipped]
    root = root.resolve()
    if apply:
        _apply_fixes(root, selected)
    elif diff:
        for change in fix.plan(root, selected):
            typer.echo(fix.patch(change), nl=False)
    results = [run_check(n, root) for n in selected]
    code = exit_code(results)
    left_out = [n for n in CHECKS if n in skipped]
    # with --diff, stdout holds the patch and nothing else
    with contextlib.redirect_stdout(sys.stderr if diff else sys.stdout):
        _report(root, results, left_out, code, as_json=as_json, output_format=output_format)
    raise typer.Exit(code)


@app.command()
def new(  # noqa: PLR0913 (one keyword per CLI option)
    part: Annotated[
        str, typer.Argument(help=f"Part to write: {', '.join(scaffold.PARTS)}.", show_default=False)
    ],
    *,
    root: Annotated[Path, typer.Option(exists=True, file_okay=False, help="Repo root.")] = ROOT_DEFAULT,
    slug: Annotated[
        str, typer.Option(help="Slug of a new decision record (part reasoning).")
    ] = "first-decision",
    force: Annotated[bool, typer.Option(help="Overwrite files that exist.")] = False,
    dry_run: Annotated[bool, typer.Option(help="Print what would be written; write nothing.")] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Machine-readable output.")] = False,
) -> None:
    """Write the template files of a part. Exit 0 all written, 1 a file existed (kept), 2 bad usage."""
    if part in scaffold.NOT_TEMPLATED:
        msg = f"{part}: {scaffold.NOT_TEMPLATED[part]}"
        raise typer.BadParameter(msg, param_hint="PART")
    if part not in scaffold.PARTS:
        msg = f"unknown part '{part}'; choose from {', '.join(scaffold.PARTS)}"
        raise typer.BadParameter(msg, param_hint="PART")
    results = scaffold.write(part, root, slug=slug, force=force, dry_run=dry_run)
    code = 0 if all(r.written for r in results) else 1
    done = "would write" if dry_run else "wrote"
    if as_json:
        typer.echo(
            json.dumps(
                {
                    "schema_version": JSON_SCHEMA_VERSION,
                    "tool": NAME,
                    "version": __version__,
                    "part": part,
                    "dry_run": dry_run,
                    "exit_code": code,
                    "files": [
                        {"path": str(r.path), "action": done if r.written else "kept"} for r in results
                    ],
                },
                indent=2,
            )
        )
    else:
        for r in results:
            typer.echo(f"{done} {r.path}" if r.written else f"exists {r.path} (kept; --force)")
    raise typer.Exit(code)


@app.command("masthead")
def masthead_cmd(
    *,
    root: Annotated[Path, typer.Option(exists=True, file_okay=False, help="Repo root.")] = ROOT_DEFAULT,
    write: Annotated[
        bool, typer.Option("--write", help="Rewrite the README block instead of checking.")
    ] = False,
) -> None:
    """Check (default) or rewrite the README masthead block. Exit 0 ok, 1 drift, 2 cannot tell."""
    root = root.resolve()
    if write:
        try:
            changed = masthead.write(root)
        except masthead.MastheadError as exc:
            typer.echo(f"unknown masthead: {exc}")
            raise typer.Exit(2) from exc
        typer.echo("wrote README.md" if changed else "unchanged README.md")
        raise typer.Exit(0)
    result = masthead.check(root)
    typer.echo(result.line())
    raise typer.Exit(exit_code([result]))


@app.command("readme")
def readme_cmd(
    *,
    root: Annotated[Path, typer.Option(exists=True, file_okay=False, help="Repo root.")] = ROOT_DEFAULT,
    write: Annotated[
        bool, typer.Option("--write", help="Rewrite the README blocks instead of checking.")
    ] = False,
) -> None:
    """Check (default) or rewrite the generated README blocks. Exit 0 ok, 1 drift, 2 cannot tell."""
    root = root.resolve()
    if write:
        try:
            changed = readme.write(root)
        except readme.CannotTellError as exc:
            typer.echo(f"unknown readme-current: {exc}")
            raise typer.Exit(2) from exc
        except readme.ReadmeError as exc:
            typer.echo(f"fail readme-current: {exc}")
            raise typer.Exit(1) from exc
        typer.echo("wrote README.md" if changed else "unchanged README.md")
        raise typer.Exit(0)
    result = readme.check(root)
    typer.echo(result.line())
    raise typer.Exit(exit_code([result]))


@app.command("quality")
def quality_cmd(
    *,
    root: Annotated[Path, typer.Option(exists=True, file_okay=False, help="Repo root.")] = ROOT_DEFAULT,
    write: Annotated[
        bool, typer.Option("--write", help="Rewrite the index of docs/quality.md instead of checking.")
    ] = False,
) -> None:
    """Check (default) docs/quality.md or rewrite its index. Exit 0 ok, 1 a problem, 2 cannot tell.

    It cannot check whether a test means the requirement, whether the number is right, or whether a gate
    actually ran.
    """
    root = root.resolve()
    if write:
        try:
            changed = write_quality(root)
        except ValueError as exc:
            typer.echo(f"fail quality: {exc}")
            raise typer.Exit(1) from exc
        typer.echo(f"wrote {QUALITY_PAGE}" if changed else f"unchanged {QUALITY_PAGE}")
        raise typer.Exit(0)
    result = check_quality(root)
    typer.echo(result.line())
    raise typer.Exit(exit_code([result]))


@app.command("quickstart")
def quickstart_cmd(
    *,
    root: Annotated[Path, typer.Option(exists=True, file_okay=False, help="Repo root.")] = ROOT_DEFAULT,
) -> None:
    """Run the README blocks marked `<!-- dossier:run -->` (CI). Exit 0 ok, 1 failed, 2 cannot tell."""
    result = run_quickstart(root.resolve())
    typer.echo(result.line())
    raise typer.Exit(exit_code([result]))


@app.command("registry")
def registry_cmd(
    *,
    root: Annotated[Path, typer.Option(exists=True, file_okay=False, help="Repo root.")] = ROOT_DEFAULT,
    write: Annotated[
        bool, typer.Option("--write", help=f"Write each {registry.COPY} instead of checking.")
    ] = False,
    live: Annotated[
        bool, typer.Option("--live", help="Also ask this repo's URLs on GitHub (uses the network).")
    ] = False,
) -> None:
    """Check (default) the READMEs package registries show. Exit 0 ok, 1 a problem, 2 cannot tell."""
    root = root.resolve()
    if write:
        changed, problems = registry.write(root)
        for name in changed:
            typer.echo(f"wrote {name}")
        for problem in problems:
            typer.echo(f"fail registry: {problem}")
        if not changed and not problems:
            typer.echo("unchanged")
        raise typer.Exit(1 if problems else 0)
    results = [registry.check(root)]
    if live:
        results.append(registry.probe(root))
    for r in results:
        typer.echo(r.line())
    raise typer.Exit(exit_code(results))


AGENT_HELP = """\
dossier {version}: check that a repo carries the documents that explain it. No LLM, no network.

COMMANDS
  dossier check [NAME] [--root DIR] [--skip CHECK]... [--fix | --diff] [--json | --format check-result]
      Run all checks, or one: {checks}.
      --fix writes the safe fixes of the checks that run, then checks; --diff prints them as a patch on stdout
      and writes nothing (the report goes to stderr). Safe means only derived text changes: marked
      `generated:` blocks (contracts), the masthead block behind `uses` badges (claims), the readme blocks
      (readme-current), the index of docs/quality.md (quality) and README.registry.md (registry). Everything
      else is only reported.
      --skip leaves a check out (repeatable): it prints "skip" and does not change the exit code.
      Default: "<status> <check>: <message>" per check, status ok | fail | unknown | n-a (nothing to
      check: not a pass), then "summary: N ok, N fail, N unknown, N n-a, N not run".
      --format check-result emits one check-result/1 JSON record per line with the same exit codes;
      a skipped check is an "info" record, one with nothing to check is "n-a".
  dossier new PART [--root DIR] [--slug SLUG] [--force] [--dry-run] [--json]
      Write the templates of a part: {parts}.
      Keeps an existing file unless --force. --dry-run writes nothing. --slug names a decision record.
  dossier masthead [--root DIR] [--write]
      Check that the README block between the `dossier:masthead` markers matches the `masthead:` section
      of dossier.yaml (exit 1 on drift); --write rewrites it. Fields: logo, logo_dark, logo_animated, alt,
      height, tagline, repo, registry (pypi|crates|npm:<name>), badges (ci, version, license),
      uses (static "uses X" badges, only for checkers the repo runs), links [{{text, url}}], needs.
  dossier readme [--root DIR] [--write]
      Check that the README blocks named in the `readme:` section of dossier.yaml match the repo (exit 1 on
      drift); --write rewrites them. blocks: badges, install, commands, docs, features; repo, docs_url.
      Each block sits between `<!-- dossier:readme-NAME:start -->` and `<!-- dossier:readme-NAME:end -->`.
  dossier quality [--root DIR] [--write]
      Check docs/quality.md (opt-in: the page, a dossier.yaml part listing it, or `Conformance:
      quality-requirements` in AGENTS.md): one yaml block per `## QA-n`, resolving measures, checks and links,
      a current index; --write rewrites the index. It cannot check whether a test means the requirement,
      whether the number is right, or whether a gate actually ran.
  dossier quickstart [--root DIR]
      Run, line by line in the repo root, each fenced shell block that follows a `<!-- dossier:run -->`
      line in README.md. Opt-in, for a CI job in a clean checkout, never a commit hook. Unmarked blocks are
      never run; a marked block must be safe to run (no sudo, no secrets). The first failing line fails
      the run (exit 1) and is printed; no marked block is exit 2.
  dossier registry [--root DIR] [--write] [--live]
      Check that no README a package registry shows (the `readme` of a publishable Cargo.toml or
      pyproject.toml) has a relative link or image, and that each README.registry.md matches the README.md
      beside it; --write generates the copies with URLs of the tag v<version>. --live also asks this repo's
      own GitHub URLs (network; for a release or a scheduled run), exit 1 on a dead one.
  dossier agent-help [--commands]
      This page; --commands prints only the usage lines, as a Markdown block for a README.
  dossier --version
      Name, version, package and schema versions.

EXIT CODES
  check: 0 all ok or n-a; 1 a check failed; 2 a check could not tell (unknown is never a pass) or bad usage.
  new:   0 all written; 1 a file existed and was kept; 2 bad usage (unknown part, identity).

JSON (schema_version {schema})
  check --json: {{"schema_version", "tool", "version", "root", "exit_code",
                 "results": [{{"check", "status", "message"}}], "skipped": [{{"check", "reason"}}]}}
  new --json:   {{"schema_version", "tool", "version", "part", "dry_run", "exit_code",
                 "files": [{{"path", "action": "wrote" | "would write" | "kept"}}]}}

INPUT
  dossier.yaml (schema {config_schema}): schema, kind (cli | library | web | service),
  parts (each: present: [paths] or exempt: reason),
  optional generated: [{{path, block, cmd}}] (block is optional) and boundaries: {{cmd}}.
  Commands are argv lists, run without a shell in the repo root, with a timeout;
  a command that is not installed gives unknown.

NOTES
  Files are read as data. Checking a repo runs only the commands that repo declares.
"""


@app.command("agent-help")
def agent_help(
    *,
    commands: Annotated[
        bool, typer.Option("--commands", help="Only the usage lines, as a Markdown block.")
    ] = False,
) -> None:
    """Print a plain-text page for AI agents: commands, flags, exit codes, JSON shape."""
    page = AGENT_HELP.format(
        version=__version__,
        checks=", ".join(CHECKS),
        parts=", ".join(scaffold.PARTS),
        schema=JSON_SCHEMA_VERSION,
        config_schema=config.SCHEMA,
    )
    if commands:
        usage = [ln.strip() for ln in page.splitlines() if ln.startswith("  dossier ")]
        typer.echo("\n".join(["```text", *usage, "```"]))
        return
    typer.echo(page, nl=False)
