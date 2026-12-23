# The other commands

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

Writes templates that pass their own checks; keeps an existing file unless `--force` (exit 1 when one was kept).
`identity` has no template: the brand kit comes from brandforge. `--dry-run` prints what it would write.
