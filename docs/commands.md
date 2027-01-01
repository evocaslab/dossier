# The commands

This list is printed by the CLI and checked by [`generated:`](configuration.md#dossieryaml). How to run `dossier check`
as a hook, an Action or in a script: [usage.md](usage.md).

<!-- dossier:commands:start -->

```text
dossier check [NAME] [--root DIR] [--skip CHECK]... [--results FILE]... [--fix | --diff] [--json | --format check-result]
dossier new PART [--root DIR] [--slug SLUG] [--force] [--dry-run] [--json]
dossier masthead [--root DIR] [--write]
dossier readme [--root DIR] [--write]
dossier quality [--root DIR] [--write]
dossier quickstart [--root DIR]
dossier registry [--root DIR] [--write | --live]
dossier index [--root DIR] [--json]
dossier trace --items FILE [--root DIR] [--diff BASE..HEAD] [--json | --format check-result]
dossier agent-help [--commands]
dossier --version
```

<!-- dossier:commands:end -->

## The registry README

Package registries resolve relative links against the wrong folder, or not at all. Name `README.registry.md` as the
`readme` in `Cargo.toml` or `pyproject.toml` and run `dossier registry --write`: it copies the `README.md` beside it with
every relative target made a URL of the release tag `v<version>` (images from the raw host). The repository comes from
`masthead.repo` or the manifest's `repository`. `dossier check` fails when the copy is out of date, so a version bump
rewrites it. `dossier registry --live` also asks those URLs (network) and fails on a dead one; run it after the tag.

## The quick start, run

`dossier quickstart` runs the README's own quick start so it cannot rot. Put `<!-- dossier:run -->` on the line
directly above a fenced shell block; the command runs that block line by line in the repo root and fails on the first
line that exits non-zero, printing the line and the end of its output. It is opt-in and meant for a CI job in a clean
checkout, never for the commit hook (it runs real commands, with no network guard).

````markdown
<!-- dossier:run -->
```bash
uv sync
uv run my-tool --version
```
````

- An unmarked block is never run, and a marker inside another fenced block is only documentation.
- A marked block must be safe to run in CI: no `sudo`, no secrets, nothing that deploys or deletes outside the checkout.
- Comments, blank lines and a leading `$ ` are skipped; a trailing `\` joins lines; each line gets 300 seconds.
- Exit 0 all lines passed, 1 a line failed, 2 no marked block or a marker with no shell block under it.

## Start the files

```bash
dossier new purpose          # WHY.md; also: dossier reasoning design contract trust help agents
dossier new reasoning --slug pick-a-db
```

Writes templates that pass their own checks once filled in (`placeholders` fails until then); keeps an existing file unless `--force` (exit 1 when one was kept).
`identity` has no template: the brand kit comes from brandforge. `--dry-run` prints what it would write.

## Index and trace

```bash
dossier index --json
dossier trace --items items.json [--diff BASE..HEAD] [--json | --format check-result]
```

`dossier index --json` lists every story id with its status and `file:line`, every retired id, and every feature id
from `docs/user-stories.md` and `docs/features.yaml` (exit 0).

`dossier trace` checks a generic JSON list of items (`id`, `affects`, `feature`, `open`) against that index: an unknown
story or feature id fails (exit 1), a retired id warns (exit 0), and a valid one passes (exit 0). With `--diff`, an
affected story id whose block did not change in the range warns unless a commit in the range carries a
`Story-unchanged:` trailer for it. Missing inputs, no story page, a bad range or missing `git` exit 2 (`unknown`).

## Proving built stories with JUnit XML

```bash
dossier check stories --results junit.xml [--results nextest.xml ...]
```

Reads one or more JUnit XML reports (pytest, `cargo nextest`, vitest) and checks that every `built` accept line's
`test:` ran and passed (all matching testcases passed, with no `<failure>`, `<error>`, or `<skipped>`). Reports
`N of M lines passed` per story and names uncounted lines (`failed`, `skipped`, `absent`). Fails when the story is
used by a `public: true` feature in `docs/features.yaml`; warns (`ok` with `warning:`) otherwise. An unreadable or
non-XML file exits 2 (`unknown`); `--results` with any check other than `stories` is a usage error (exit 2).
