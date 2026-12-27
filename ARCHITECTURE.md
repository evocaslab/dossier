# Architecture of dossier

<!-- rests_on: src/dossier/checks.py, src/dossier/cli.py, src/dossier/model.py, src/dossier/config.py -->

Reviewed against the code on 2026-12-25.

## Context

A maintainer, a CI job or a commit hook runs `dossier check` in a repo. dossier reads files under the repo root and,
only when the repo's `dossier.yaml` or `pyproject.toml` declares one, runs a command there (`generated:` renderers,
the `boundaries` tool). It writes nothing during a check; `dossier new` writes template files.
`dossier quickstart` is the other way commands run: it executes the README shell blocks marked
`<!-- dossier:run -->`, for a CI job.

## Containers

One Python package, `src/dossier/`, in layers (import-linter enforces them, `[tool.importlinter]` in `pyproject.toml`):

| Layer | Modules | Role |
| --- | --- | --- |
| entry | `cli.py`, `__main__.py` | Typer commands `check`, `new`, `registry`, text and `--json` output, exit codes |
| registry | `checks.py`, `fix.py`, `scaffold.py` | `CHECKS` maps a name to a check; `fix` plans and writes the safe fixes; `scaffold` writes templates from `templates/` |
| checks | `decisions.py`, `stories.py`, `freshness.py`, `contracts.py`, `boundaries.py`, `masthead.py`, `registry.py`, `agents.py`, `features.py`, `readme.py` | one check each, `check(root) -> Result` |
| base | `config.py`, `util.py` | `dossier.yaml` reader; result helpers, fences, headings, front matter, dates |
| wiring | `wiring.py` | which ecosystem checkers the repo's hooks, workflows and recipes run (the `uses` badges) |
| model | `model.py` | `Result`, `Status`, the exit code rule |

`front-door` is `frontdoor.py`; `links` and `dossier` live in `checks.py` itself. `placeholders.py` is a layer of
its own between the checks and the base: it reads the templates' table from `config.py`.

The `drift` check is `drift.py` and the `reachable` check is `reachable.py`, both of the checks layer. The `quality`
check, `quality.py`, is a layer of its own just above the other checks; it and `stories` read the names of a repo's
tests through `testindex.py`, in the base layer. `quickstart.py` backs the command of that name and is not in `CHECKS`.

## Invariants

- A check never writes and never uses the network ([D-261124-deterministic-checks](docs/decisions/D-261124-deterministic-checks.md)).
  Only `check --fix` writes, and only text derived from another source ([safe fixes](docs/checks.md#safe-fixes)).
- A missing input or tool gives `unknown`; `unknown` exits 2 and is never a pass.
- Commands come only from the repo's own files, as argv lists with no shell, with a timeout.

## Where to start reading

- `src/dossier/checks.py`: the list of checks and the three first ones.
- `src/dossier/model.py`: what a result line is and how the exit code is chosen.
- `tests/fixtures/<check>/{pass,fail}`: one small repo per outcome.
