# Configuration

## `dossier.yaml`

```yaml
schema: 1
kind: cli            # cli | library | web | service
parts:               # identity purpose reasoning design contract trust help agents
  purpose:
    present: [README.md, WHY.md]
  identity:
    exempt: no brand yet
```

Optional keys: `generated: [{path, cmd}]` (a file that must equal the command's output), `boundaries: {cmd}`
(an import-rule tool) and `drift: {max_commits: N}` (fail `dossier check drift` when a page's `rests_on:` globs saw
more than `N` commits after the page's last commit; default warns only). Commands are lists of words, run without a
shell; a missing tool is `unknown`.

With `block: NAME` a `generated` entry compares only the lines between two marker lines of a page, for example a
command list in a README. Each marker is on its own line, once; a missing marker fails.

```yaml
generated:
  - path: README.md
    block: commands # <!-- dossier:commands:start --> ... :end -->
    cmd: [uv, run, --frozen, dossier, agent-help, --commands]
```

### `version: tag`: the release tag is the version

For a repo with no manifest, where the release tag is the only version source. `check contracts` then takes the highest
`vX.Y.Z` (or `X.Y.Z`) git tag merged into `HEAD`, pre-releases ignored, and asks `CHANGELOG.md` for its heading; a
manifest is not read. No such tag is `unknown`, so a CI checkout must fetch the tags (`actions/checkout` with
`fetch-depth: 0`).

```yaml
version: tag
```

### `readme_shape`: a short README

`dossier check readme-shape` only warns until you ask for more:

```yaml
readme_shape:
  max_lines: 140   # fail above this; replaces the aim of 100 lines
  strict: true     # every other warning of the check fails too
```

Start with today's length of a long README and lower `max_lines` each time you move a part out. The number may only go
down: the check compares it with every earlier version of `dossier.yaml` in git and fails when it was lower before. A
shallow clone hides the earlier versions, so a CI job that should catch this needs `fetch-depth: 0`. An older dossier
ignores the key.

### `profile`: a smaller set for private repos

`profile: internal` asks for what the maintainer and an agent need. Without the key (or with `profile: public`) the
[rules of each check](checks.md) apply unchanged. A repo about to go public drops the key.

```yaml
schema: 1
kind: service
profile: internal    # public (default) | internal
parts:
  purpose:  {present: [README.md]}
  agents:   {present: [AGENTS.md]}
  design:   {present: [ARCHITECTURE.md]}
  recovery: {present: [docs/runbook.md, docs/backup.md]}
```

| Asked for | `internal` |
| --- | --- |
| `purpose`, `agents` (with `AGENTS.md`) | required, no exemption |
| `design`, `recovery` | required for `web` and `service` (present, or exempt with a reason) |
| `reasoning`, stories, changelog | checked only when present |
| `identity`, `trust`, `help`, `contract` | not asked |
| README | title, sentence, maturity line, one run section (`## Quick start`, `## Run` or `## Usage`) with a code block |
| README links | any one listed `reasoning` page (or `WHY.md`), any one listed `design` page (or `ARCHITECTURE.md`), and any one listed `recovery` page (for each listed, non-exempt part) |

`recovery` (where it runs, runbook, backup) is a part name only in a file that has a `profile` key. In the internal
profile `stories`, `decisions` and `contracts` pass when their file is absent; `freshness` and `boundaries` behave as
for any repo (`--skip` them where they do not apply).

## README blocks

`dossier readme` writes parts of the README from facts the repo already has; `dossier readme --write` fills them,
plain `dossier readme` and `dossier check readme-current` fail on drift. Name the blocks and put a marker pair for each:

```yaml
readme:
  blocks: [badges, install, commands, docs, features]
  repo: <owner>/<name>                  # default: masthead.repo
  docs_url: https://example.com/docs/   # optional, adds a badge
```

```markdown
<!-- dossier:readme-install:start -->
<!-- dossier:readme-install:end -->
```

| Block | Source |
| --- | --- |
| `badges` | `ci.yml` (else `check.yml`), the latest tag (once `CHANGELOG.md` names a version), the license, `requires-python` or `rust-version`, `docs_url`, an OpenSSF Scorecard workflow |
| `install` | the name in the root `pyproject.toml`, `Cargo.toml` or `package.json` (a Cargo workspace: the member named after the repo, else the only publishable one), `kind`, and the declared version as tag `vX.Y.Z` (`0.0.0...`: the latest release tag) |
| `commands` | recipes with a doc comment, from `just --dump` (no recipe runs) |
| `docs` | the pages that exist: architecture, user stories, decisions, changelog, contributing, security |
| `features` | `docs/features.yaml`: entries with `public: true`, `built`, and every named story `built` |

Only the lines between the markers change. A missing marker pair fails; a missing tool or fact is `unknown`.

## The masthead

`dossier masthead` keeps the top block of the README in step with a `masthead:` section of `dossier.yaml`. Put two
markers in the README (`<!-- dossier:masthead:start -->` and `<!-- dossier:masthead:end -->`); `dossier masthead
--write` fills between them, plain `dossier masthead` exits 1 on drift (2 when markers or section are missing).

```yaml
masthead:
  logo: brand/logo.svg            # required
  logo_dark: brand/logo-dark.svg  # optional: a prefers-color-scheme: dark source
  logo_animated: brand/logo.webp  # optional <source>, shown unless the reader prefers reduced motion (see below)
  logo_animated_dark: brand/logo-dark.webp  # optional: the animation for dark themes
  alt: "my logo"
  height: 64
  tagline: One sentence.
  repo: owner/name                # for the ci and license badges
  registry: pypi:name             # pypi | crates | npm, for the version badge
  badges: [ci, version, license]
  uses: [tierline, dossier]       # static "uses X" badges, only for checkers the repo runs (see below)
  links: [{text: Changelog, url: CHANGELOG.md}]
  needs: true                     # a "Needs:" line of the required run/develop tools in needs.yaml; links docs/needs.md if present
```

Badge URLs are built from `repo` and `registry`, never fetched. Per-platform variants (PyPI, crates.io, npm) and SVG
conversion are not built yet.

**Animation and dark themes.** `logo_animated` comes before `logo_dark`, so it is what a dark-theme reader sees
too: use a file that follows `prefers-color-scheme` itself, or name a dark one in `logo_animated_dark` (a WebP or GIF
cannot adapt).

**An animated logo on package pages.** PyPI drops `<source>` elements, so `logo_animated` and `logo_dark` show only
where `<picture>` works. To animate everywhere, make `logo` an SVG that animates with CSS inside
`@media (prefers-reduced-motion: no-preference)` and whose unanimated state is the full logo
([brandforge](https://github.com/evocaslab/brandforge) writes such files), and leave `logo_animated` unset.

**`uses` badges** name a checker, not a result: the badge says `uses tierline`, never "passing". Names:
`brandforge`, `dossier`, `needs`, `ommascore`, `public-ready`, `svgward`, `tierline`. Each needs evidence in the repo,
or `dossier masthead` and the `claims` check fail: a pre-commit hook (not a manual one), a step of a workflow that a
push, pull request or schedule starts, or a just recipe one of these calls, running the tool's check (`tierline check`,
`ommascore verdict`, ...). A line that swallows the failure (`|| true`, `--warn`, `continue-on-error`) does not count,
and a script file that a recipe calls is not read.
