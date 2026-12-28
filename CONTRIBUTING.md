# Contributing

dossier is a small hobby project with one maintainer: there is no SLA or support contract, a first answer is meant to
come within a week, and a closed issue is not a verdict on you. Forks are welcome.

## Set up and check

```bash
prek install   # once per clone: the commit hooks (file checks, secret scan, ruff)
just q-check   # uv sync, ruff, needs.yaml, reuse, zizmor, basedpyright, cargo fmt/clippy/test, pytest, dossier check
just release 1.2.3    # maintainer, on main: the gate, then tag v1.2.3 and push it
```

All steps must pass; CI runs the same recipe on every pull request, and its `gate` job must be green before a merge:
[![ci](https://github.com/evocaslab/dossier/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/evocaslab/dossier/actions/workflows/ci.yml).

## External links

The `links` workflow runs [lychee](https://github.com/lycheeverse/lychee) over `README.md` and `docs/` every Monday at
03:17 UTC, and by hand with `gh workflow run links.yml`. A red run lists the dead links; it blocks nothing.

## Adding a check

1. A module in `crates/dossier/src/checks/` with `NAME` and `check(root) -> Result<CheckResult>`; register it in `CHECKS` (`crates/dossier/src/checks/mod.rs`).
2. Fixtures `tests/fixtures/<name>/pass` and `fail`; the parametrized tests pick them up.
3. A missing input or tool returns `unknown`, never `ok`.
4. The repo's own dossier passes the new rule in the same change.
5. A line in `CHANGELOG.md` and the check list in [docs/checks.md](docs/checks.md).

## Pull requests

Every commit of an outside contribution carries a `Signed-off-by` line (`git commit -s`): with it you certify the
[Developer Certificate of Origin 1.1](https://developercertificate.org/). There is no contributor agreement. Say in the pull request if an AI
tool wrote part of the change; you must understand and be able to explain all of it. A vulnerability goes through
[SECURITY.md](SECURITY.md), not an issue.

## Questions

Open an issue. Larger changes: an issue first, then a decision record in `docs/decisions/`.
