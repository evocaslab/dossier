# Ways to run dossier

## Without installing

```bash
uvx --from evocaslab-dossier==0.10.0 dossier check
uvx --from git+https://github.com/evocaslab/dossier@v0.10.0 dossier check
```

In a clone of dossier itself: `uvx --from . dossier check`.

## One check, or a few skipped

```bash
dossier check links                   # one check
dossier check --skip boundaries       # all but one; repeatable, and shown in every output format
dossier check --diff                  # the safe fixes as a patch; --fix writes them
```

What a safe fix is: [docs/checks.md](checks.md#safe-fixes).

## Output for scripts

| Option | Prints |
| --- | --- |
| none | one line per check and a `summary:` line that also counts the checks not run |
| `--json` | one JSON object with a `schema_version` |
| `--format check-result` | one check-result/1 JSON record per line; a skipped check is an `info` record with the reason |

The exit codes are the same for all three. `--format` together with `--json` is a usage error (exit 2). `n-a` says there
was nothing to check; it is not a pass. `dossier agent-help` prints the commands, flags, exit codes and formats as one
plain-text page.

## As a commit hook

With prek or pre-commit:

```yaml
- repo: https://github.com/evocaslab/dossier
  rev: v0.10.0
  hooks: [{id: dossier}]
```

The hook builds from source with Cargo and passes `--skip boundaries`; run that check where the project environment
exists (`dossier check boundaries`). If your `generated:` commands need the project too, set
`args: [--skip, boundaries, --skip, contracts]`.

## As a GitHub Action

Pin the tag's commit SHA; the comment names the tag. An unreleased ref on `main` runs the last released version.

```yaml
- uses: evocaslab/dossier@<40-char sha> # v0.10.0
  with:
    mode: check # check | masthead-check | masthead-update
    check: "" # one check, or empty for all (mode check)
```

`masthead-check` fails the job when the README masthead drifts from `dossier.yaml`; `masthead-update` rewrites it in
the workspace, and a later step (for example a pull-request action) commits it.

## As one file

Copy [standalone/dossier.py](../standalone/dossier.py), pinned to this release's tag, into any repo and run
`uv run --script dossier.py check`.
