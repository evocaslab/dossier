# Architecture of dossier

<!-- rests_on: crates/dossier/src/checks/mod.rs, crates/dossier/src/cli.rs, crates/dossier/src/model.rs, crates/dossier/src/config.rs -->

Reviewed against the code on 2026-12-28.

## Context

A maintainer, a CI job or a commit hook runs `dossier check` in a repo. dossier reads files under the repo root and,
only when the repo's `dossier.yaml` or `pyproject.toml` declares one, runs a command there (`generated:` renderers,
the `boundaries` tool). It writes nothing during a check; `dossier new` writes template files.
`dossier quickstart` is the other way commands run: it executes the README shell blocks marked
`<!-- dossier:run -->`, for a CI job.

## Containers

One Rust crate, `crates/dossier/` (packaged for PyPI with `maturin` `bindings = "bin"`):

| Layer | Modules | Role |
| --- | --- | --- |
| entry | `main.rs`, `bin/evocaslab-dossier.rs`, `cli.rs` | `clap` commands `check`, `new`, `masthead`, `readme`, `quality`, `quickstart`, `registry`, `index`, `trace`, `agent-help`, text and `--json` output, exit codes |
| registry | `checks/mod.rs`, `fix.rs`, `scaffold.rs` | `CHECKS` maps a name to a check; `fix` plans and writes safe fixes; `scaffold` writes templates embedded from `templates/` |
| checks | `checks/*.rs` | one check each, `check(root) -> Result<CheckResult>` |
| base | `config.rs`, `text.rs`, `pyfs.rs`, `proc.rs`, `yv.rs`, `pat.rs`, `diff.rs`, `error.rs`, `wiring.rs` | `dossier.yaml` reader; result helpers, fences, headings, front matter, dates, subprocess runner; which ecosystem checkers the repo's hooks, workflows and recipes run (the `uses` badges, `wiring.rs`) |
| model | `model.rs` | `CheckResult`, `Status`, the exit code rule |

A lower layer never names a module of a higher one: `tests/test_layers.py` holds it, in the gate and as this
repo's `boundaries` command.

`quickstart.rs` backs the command of that name and is not in `CHECKS`. `checks/testindex.rs` reads test names for
`stories` and `quality`.

## Invariants

- A check never writes and never uses the network ([D-261124-deterministic-checks](docs/decisions/D-261124-deterministic-checks.md)).
  Only `check --fix` writes, and only text derived from another source ([safe fixes](docs/checks.md#safe-fixes)).
- A missing input or tool gives `unknown`; `unknown` exits 2 and is never a pass.
- Commands come only from the repo's own files, as argv lists with no shell, with a timeout.

## Where to start reading

- `crates/dossier/src/checks/mod.rs`: the list of checks and the runner.
- `crates/dossier/src/model.rs`: what a result line is and how the exit code is chosen.
- `tests/fixtures/<check>/{pass,fail}`: one small repo per outcome.
