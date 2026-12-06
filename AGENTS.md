# dossier: instructions for AI agents

Python 3.12+ uv project, Typer CLI, package `evocaslab-dossier`, commands `dossier` and `evocaslab-dossier`.

## Gate

```bash
just q-check
```

It runs `uv sync`, ruff (format and lint), needs.yaml, zizmor (workflows), basedpyright, pytest and `dossier check`.
The `gate` job in `.github/workflows/ci.yml` runs the same recipe on every pull request and is the required check on
`main`: land through a pull request once it is green.

Ruff selects `ALL`; fix findings instead of adding ignores. The repo checks itself: `dossier check` must exit 0.

## Rules

- Checks are deterministic: no LLM, no network; a missing tool or input is `unknown`
  ([D-261124-deterministic-checks](docs/decisions/D-261124-deterministic-checks.md)).
- Commands run only when the checked repo declares them, as argv with no shell and a timeout.
- Keep the import layers in `pyproject.toml` (`[tool.importlinter]`); see [ARCHITECTURE.md](ARCHITECTURE.md).
- A new check: follow [CONTRIBUTING.md](CONTRIBUTING.md#adding-a-check).
- A `built` user story names tests that exist; update `docs/user-stories.md` when behaviour changes.
- Every release: bump `version` in `pyproject.toml`, add the `## X.Y.Z - date` heading in `CHANGELOG.md`, tag `vX.Y.Z`.
- Work in a worktree under `.worktrees/`; the backlog for this repo lives in HQ (`evocaslab/hq`, `docs/backlog/`).

## Dev flow

Repo kind: **library / uv tool** (a PyPI package, a prek hook and a GitHub Action, one tag `vX.Y.Z` for all three).
Flow: [HQ dev-flow](https://github.com/evocaslab/hq/blob/main/practices/dev-flow.md); the model is
`docs/architecture/dev-flow` (Atlas). The gate is light (no browser, no e2e), so every tier runs the one recipe.

| Tier | Where | What runs |
| --- | --- | --- |
| T0 commit | none in this repo (the machine's commit hooks only) | nothing repo-specific; the hook this repo publishes is `.pre-commit-hooks.yaml` |
| T1 push | `just q-check` | `uv sync`, ruff, needs.yaml, zizmor, basedpyright, pytest, `dossier check` |
| T2 landing | `ci.yml` on a pull request, required check `gate` | `just q-check` |
| T3 main | `ci.yml` on push to main | `just q-check` again; a release tag needs it green |
| T4 nightly | none | Dependabot (grouped) only; no heavy suite to move here |

- Releases: tag `vX.Y.Z` by hand after the gate passed on main (no release recipe: a gap, follow-up item in HQ).
  `release.yml` checks tag = `pyproject.toml` version, lint, types, tests and `dossier check`, builds, creates the GitHub
  release and publishes to PyPI when `PUBLISH_PYPI` is `true`. That run is the smoke; there is no deployed
  environment and no stage. Rollback = yank plus a patch release.
- Changelog: a user-visible change adds its line under `## Unreleased` in `CHANGELOG.md` in the same commit; the release
  renames that section to `## X.Y.Z - date`, and the `contracts` check fails when the version has no heading. Internal-only
  changes are not listed.

## Using the tool in other repos

See [skills/dossier/SKILL.md](skills/dossier/SKILL.md).
