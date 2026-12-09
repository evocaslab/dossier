# Contributing

dossier is a small hobby project with one maintainer: there is no SLA or support contract, a first answer is meant to
come within a week, and a closed issue is not a verdict on you. Forks are welcome.

## Set up and check

```bash
prek install   # once per clone: the commit hooks (file checks, secret scan, ruff)
just q-check   # uv sync, ruff, needs.yaml, zizmor, basedpyright, pytest, dossier check
```

All steps must pass; CI runs the same recipe on every pull request, and its `gate` job must be green before a merge.

## Adding a check

1. A module in `src/dossier/` with `NAME` and `check(root) -> Result`; register it in `CHECKS` (`checks.py`).
2. Fixtures `tests/fixtures/<name>/pass` and `fail`; the parametrized tests pick them up.
3. A missing input or tool returns `unknown`, never `ok`.
4. The repo's own dossier passes the new rule in the same change.
5. A line in `CHANGELOG.md` and the check list in `README.md`.

## Pull requests

Sign off your commits (`git commit -s`, the [DCO](https://developercertificate.org/)). Say in the pull request if an AI
tool wrote part of the change; you must understand and be able to explain all of it. A vulnerability goes through
[SECURITY.md](SECURITY.md), not an issue.

## Questions

Open an issue. Larger changes: an issue first, then a decision record in `docs/decisions/`.
