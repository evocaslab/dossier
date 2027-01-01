# dossier: instructions for AI agents

Rust CLI (crate `evocaslab-dossier`, in `crates/dossier/`), packaged for PyPI with `maturin` (`bindings = "bin"`), commands `dossier` and `evocaslab-dossier`.

## Gate

```bash
just q-check
```

It runs `uv sync`, ruff (format and lint), needs.yaml, `reuse lint`, zizmor (workflows), basedpyright, `just q-rust`
(fmt, clippy, unit tests and binary build), pytest against the built binary, and `dossier check`.
The `gate` job in `.github/workflows/ci.yml` runs the same recipe on every pull request and is the required check on
`main`: land through a pull request once it is green.

Ruff selects `ALL`; fix findings instead of adding ignores. The repo checks itself: `dossier check` must exit 0.

## Rules

- Checks are deterministic: no LLM, no network; a missing tool or input is `unknown`
  ([D-261124-deterministic-checks](docs/decisions/D-261124-deterministic-checks.md)).
- Commands run only when the checked repo declares them, as argv with no shell and a timeout.
- Keep the Rust crate self-contained under `crates/dossier/`; see [ARCHITECTURE.md](ARCHITECTURE.md).
- A new check: follow [CONTRIBUTING.md](CONTRIBUTING.md#adding-a-check).
- A `built` user story names tests that exist; update `docs/user-stories.md` when behaviour changes.
- Every release: bump `version` in `pyproject.toml` and `Cargo.toml` (then `cargo update --workspace`), add the `## X.Y.Z - date` heading in `CHANGELOG.md`, move the pin
  in `standalone/dossier.py` and the hand-written `vX.Y.Z` and `==X.Y.Z` lines of `docs/usage.md`, run `uv lock`,
  `dossier readme --write` and `dossier registry --write`, land, then `just release X.Y.Z` on `main`.
- Work in a worktree under `.claude/worktrees/`; the backlog for this repo lives in the maintainer's HQ repo.

## Dev flow

Repo kind: **library / uv tool** (a PyPI package, a prek hook and a GitHub Action, one tag `vX.Y.Z` for all three).
Flow: the maintainer's `practices/dev-flow.md`; the model is
`docs/architecture/dev-flow` (Atlas). The gate is light (no browser, no e2e), so the tiers from T1 on use the one
recipe. Run `prek install` once per clone.
Conformance: dev-flow

| Tier | Where | What runs |
| --- | --- | --- |
| T0 commit | `prek` hooks (`.pre-commit-config.yaml`) | file checks, gitleaks on the staged changes, ruff, basedpyright |
| T1 push | `just q-check`, by hand before hand-back | `uv sync`, ruff, needs.yaml, reuse lint, zizmor, basedpyright, cargo fmt/clippy/test, pytest, `dossier check` |
| T2 landing | `ci.yml` on a pull request, required check `gate` | `just q-check` |
| T3 main | `ci.yml` on push to main | `just q-check` again; a release tag needs it green |
| T4 nightly | `nightly.yml`, daily at 02:34 UTC and by hand | `just q-check`, the hooks, `gitleaks-history` over the whole git history |

- `hq repos-commit` leaves the type check to CI: after a change to Python files run
  `prek run basedpyright --all-files` before landing.
- A red T4 blocks the next release tag, never a landing.
- Releases: `just release X.Y.Z` on a clean `main` equal to `origin/main`. It runs the gate, then `scripts/release.sh`
  refuses without the version, its changelog heading and a green latest nightly, and pushes the tag `vX.Y.Z`.
  `release.yml` checks tag = `pyproject.toml` version, lint, types, tests and `dossier check`, builds, creates the GitHub
  release, publishes the crate to crates.io (trusted publishing, environment `crates-io`) and publishes to PyPI when
  `PUBLISH_PYPI` is `true`. That run is the smoke; there is no deployed
  environment and no stage. Rollback = yank plus a patch release.
- Changelog: a user-visible change adds its line under `## Unreleased` in `CHANGELOG.md` in the same commit; the release
  renames that section to `## X.Y.Z - date`, and the `contracts` check fails when the version has no heading. Internal-only
  changes are not listed.
- A refusal at commit or landing is fixed at its cause on the branch, then run again. Never `--no-verify` or `SKIP=`,
  never a hand-written push to main; a weakened gate needs a `Gate-change:` line.
- WIP is committed and pushed to the work branch too. An unlanded or WIP branch merges `origin/main` first, then
  continues, and lands only by the dev flow.

## Using the tool in other repos

See [skills/dossier/SKILL.md](skills/dossier/SKILL.md).

## Tasks live in HQ

This repo keeps no `docs/backlog/B-*.md` files: its tasks live in HQ's backlog (`backlog_repo.source = hub`,
exported at `5adb59ca808a5a919ebe0e1a8fd875f640f18ccb`). Pick, claim, note, file and close them with the `hq` MCP (`backlog_next`,
`backlog_file`, `backlog_done`) or `hq backlog`; the `no-backlog-files` hook refuses an item file. The old
text of an item: `git show 5adb59ca808a5a919ebe0e1a8fd875f640f18ccb:docs/backlog/<id>.md`. Practice: `tasks-in-hq` in HQ's
`practices/` (no link: HQ is private and this file may be public).
