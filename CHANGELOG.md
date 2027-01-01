# Changelog

All notable changes. Versions follow semver; one tag `vX.Y.Z` publishes the package, the hook rev and the Action.

## Unreleased

- The agent skill covers the README commands, and WHY.md compares them with other tools and says what stays out.
- Fixed: quality index markers, agent commands and rules, and YAML blocks respect the opening fence's
  character and length. `quality` rejects future dates for manual checks.
- `registry` rejects combining `--write` and `--live` so a requested live check cannot be silently skipped.

- Fixed: `registry` takes the version and repository of a maturin package from its Cargo.toml also when that crate has
  `publish = false` or no readme.
- Fixed: `contracts` wants a changelog heading for exactly the declared version, outside code blocks: `1.0.0-rc.1` no
  longer stands for `1.0.0`.
- `quality` recognizes Just recipes with default arguments. `registry` resolves inherited Cargo README paths
  from the workspace root.
- Markdown checks respect fence lengths and markers, ignore example review dates and resolve encoded heading
  and recovery links. Inline backticks no longer hide marked quickstart blocks.
- Fixed: `registry` no longer rewrites or reports links inside a code block that holds another fence line.
- Fixed: `registry` reads a code span closed by an equal backtick run, and no longer takes text after a code span
  for a reference definition. `stories` keeps a block open over a shorter or different fence line, and a
  multi-line skip or test attribute stays with its test.
- The trademark notice names both code licences (MIT or Apache-2.0).
- `front-door` no longer counts “User guide” as a run section. Masthead badges reject missing package names
  and malformed repository names.
- **New check `readme-shape`:** warns when README.md is no longer a front page: over 100 lines, one section longer than
  the rest, over 150 words before the first code block, a sentence said twice, a page under `docs/` that the README
  does not reach, or a heading without its icon (`## Install 📦`; the table is in docs/checks.md). `readme_shape: {max_lines: N, strict: true}` in `dossier.yaml` makes it fail; `max_lines` may only go
  down. The size warning of `links` (150 lines) moved here.
- `front-door` says when the README has a status line whose word it does not know (it used to report no maturity line).
- `links` computes the anchor of a heading that ends with an emoji as GitHub does: `## Install 📦` is `#install-`.
- Fixed: the commands that write check where the target file is before they write it.
- Fixed: `stories` finds Go tests (`func TestX` in `_test.go` files).
- Fixed: `quickstart` handles fences longer than three backticks, `stories` checks tests when `status: built` is quoted
  or has extra spaces, `readme-shape` check-result records no longer double the `readme-shape.` prefix, and `registry`
  rewrites repo-root-relative links.

## 0.10.0 - 2026-12-29

- **Release:** the macOS wheels are cross-built on Linux with Zig; the release needs no macOS runner.
- **Release:** a version tag now publishes the crate `evocaslab-dossier` to crates.io from `release.yml` (trusted
  publishing, no stored token); a version already there is skipped.
- **`dossier check stories --results FILE`:** reads one or more JUnit XML reports (pytest, `cargo nextest`, vitest) and
  proves that every `built` accept line's `test:` ran and passed. Reports `N of M lines passed` per story and names
  uncounted lines (`failed`, `skipped`, `absent`). Fails when the story is in `usecases` of a `public: true` feature in
  `docs/features.yaml`, warns otherwise, and exits 2 (`unknown`) on unreadable or non-XML files.
- **`dossier index` and `dossier trace`:** `dossier index [--json]` lists story ids (with status and `file:line`),
  retired ids, and feature ids from `docs/user-stories.md` and `docs/features.yaml`. `dossier trace --items FILE
  [--diff BASE..HEAD]` checks a generic JSON list of items (`id`, `affects`, `feature`, `open`) against that index
  (unknown id fails, retired warns, valid passes; `--diff` warns when an affected story block did not change without a
  `Story-unchanged:` trailer).
- **Strict `stories` YAML parsing:** `dossier check stories` now parses each story's fenced `yaml` block strictly
  (allowed keys `schema`, `id`, `actor`, `goal`, `why`, `status`, `accept` (`gwt`, `test`), `proof` (`cmd`, `screen`);
  `schema` is integer `1`, scalar fields are strings, `accept` is a list of mappings, `proof` is a mapping). Unknown
  keys (`stories.key-unknown`) and wrong types (`stories.wrong-type`) now fail and name `docs/user-stories.md:LINE:COL`,
  which can fail a repo that passed before.

## 0.9.0 - 2026-12-28

- **Rust binary:** the `dossier` CLI is now the compiled Rust binary (`crates/dossier/`), with the same output,
  exit codes and `--json` / `--format check-result` schemas.
- **No Python dependencies or import API:** PyPI ships binary wheels (`maturin`, `bindings = "bin"`) and an sdist
  with no runtime Python dependencies; `import dossier` is removed.
- **Pre-commit hook:** unchanged in use (same `id`, `entry` and `--skip boundaries`), but its install now compiles the
  binary with `maturin` (Rust is fetched when the machine has none), so the first run is slower.
- **GitHub Action:** `action.yml` installs the published wheel matching the action checkout's `pyproject.toml` via
  `uv tool run` (an unreleased ref on `main` runs the last released version).
- **Standalone script:** `standalone/dossier.py` pins `evocaslab-dossier==0.9.0` and delegates to the installed binary.

## 0.8.2 - 2026-12-28

- The README `badges` block shows a release badge of the latest tag, not of the latest GitHub release, and only once
  `CHANGELOG.md` names a version.
- Fixed: the license badge links the license file that exists (`LICENSE.md` or `LICENSE.txt` too), in the README
  blocks and the masthead.
- The `install` block of a Cargo command-line tool says `--locked` when the repo has a `Cargo.lock`.

## 0.8.1 - 2026-12-28

- Fixed: the README `badges` license badge of a dual-licensed package names the manifest's licenses; GitHub's badge
  showed "not identifiable by github".
- `registry --live` asks a URL again (after 2, 8 and 20 s) when the host answers 429 or 5xx, or does not answer, so one
  bad answer no longer stops a release.
- **Needs link:** with `needs: true`, the `Needs:` line of the README block ends in an "all needs" link to
  `docs/needs.md` when that page exists; `dossier registry --write` makes it a tag URL in `README.registry.md`, and
  `check` fails on an older block.

## 0.8.0 - 2026-12-28

- The README `install` block works for a Cargo workspace (the member named after the repo, else the only publishable
  one) and for a `package.json` package (`pnpm add github:<repo>#vX.Y.Z`). A `0.0.0` version takes the latest release
  tag.
- The README `badges` block shows the CI badge of `check.yml` when there is no `ci.yml`.
- Fixed: `check` no longer stops with a traceback at a file that is not UTF-8 or cannot be read. That check is
  `unknown` and names the file; the others still run.
- A repo without `dossier.yaml` is told the command that writes one.

## 0.7.0 - 2026-12-27

- **Generated README blocks**: `dossier readme [--write]` and the check `readme-current` keep badges, install lines,
  `just` commands, doc links and public features in step with the repo, opted in with `readme:` in `dossier.yaml`.
- **New check `features`** (stricter for a repo that has `docs/features.yaml`): a `built` feature that names a story
  that is not `built`, or a malformed entry, fails.
- **`check drift` is faster on a large repo**: it reads the history once for all pages, and only below the folders
  their `rests_on:` paths can match.
- Fixed: `check drift` counts a file moved out of the watched paths, and sees paths with non-ASCII letters. A page may
  report more commits than before.
- Fixed: `check drift` reads a history with a path or a commit subject that is not UTF-8, or that holds control
  characters.
- Fixed: `check links` accepts a link to an HTML anchor (`<a id="x">`, `<a name="x">`, any opening tag's `id`; quoted or
  not, over several lines too). One inside code or an HTML comment, or escaped with `\<`, does not count.
- **`check links` is stricter**: a link to a file outside the repo fails, also when the file exists on this machine. In
  a folder of a larger git repo, links to the rest of that repo still pass.
- Fixed: `quality --write` and `check --fix` put the index between the marker lines, not inside a sentence or code
  block that only mentions the markers.
- Fixed: `contracts` and `boundaries` look up a command such as `./scripts/gen.sh` in the checked repo, also when
  run from another folder.
- Fixed: the target of a link around an image (`[![badge](img.svg)](page.md)`) is read.
- Fixed: `check links` and `frontdoor` accept `%20` escapes, `?query` and links from the repo root (`/docs/x.md`).
  `check links` no longer passes a path that exists only on the machine.
- Fixed: a broken `pyproject.toml`, `Cargo.toml` or `package.json` is `unknown` in `contracts` and `boundaries`,
  and a masthead badge that is not a word is a config error; both used to crash.
- **`check --fix` and `--diff`**: the safe fixes of `contracts` (marked `generated:` blocks), `claims`, `quality` and
  `registry`; only derived text is rewritten, a second run changes nothing.
- **What did not run is visible** (changed output): a check with nothing to apply to (not opted in, nothing declared,
  exempt or optional in the internal profile) is `n-a`, not `ok`; `--skip` writes an `info` record in
  `--format check-result` and a `skipped` list in `--json`; the text output ends with a `summary:` line. Exit codes are
  unchanged. A baseline for `ommascore diff` that holds a `pass` of such a check has to be taken again.
- **New check `placeholders`** (stricter): a page `dossier new` writes that still holds a `<...>` of its template fails,
  each named with file and line. Fill in or delete what it lists; to quote a placeholder, put it in code; to postpone,
  pass `--skip placeholders`. Code, HTML comments, `\<` escapes and `<file>` in a story's `cmd:` do not count;
  `...` counts on decision pages only.
- Fixed: `check links` no longer checks a link written inside inline code, or inside a fenced block that is quoted or
  holds a shorter fence.
- Fixed: `check links` keeps an underscore inside a word (and inside code) in a heading's anchor, as GitHub does, so a
  correct link to such a heading no longer reads as broken.
- **`dossier new purpose`** leaves WHY.md `Checked on` open (`<date checked>`) instead of writing today's date.
- Fixed: the `AGENTS.md` template was left out of git source archives (the GitHub Action among them) and of the
  source distribution, so `dossier new agents` could not read it there.

## 0.6.0 - 2026-12-23

- **`version: tag`** in `dossier.yaml`, for a repo whose release tag is its only version source: `check contracts`
  reads the highest `vX.Y.Z` tag merged into `HEAD`, and is `unknown` when there is none.
- **Docs:** the README keeps what a first user needs; the check list, `dossier.yaml` and the other commands moved to `docs/`.

## 0.5.0 - 2026-12-23

- **`profile: internal`** in `dossier.yaml`, a smaller set for private repos: `check dossier` and `check front-door`
  read it, `web` and `service` kinds need a `recovery` part linked from the README, and `stories`, `decisions` and
  `contracts` pass when their file is absent. Without the key nothing changes.
- **New check `quality`** and command `dossier quality [--write]`: `docs/quality.md` states quality requirements as
  keyed yaml blocks; measures, check references and links must resolve and the index must be current. Opt-in: a repo
  without the page passes.
- **Stories:** a `built` entry's test may be a shell function in a `*.sh` file of a test folder
  (`name() {` or `function name {`).
- **Contracts:** the declared version is also read from a manifest up to two folders down (`rust/Cargo.toml`,
  `app/ui/package.json`); the root still wins, hidden, `node_modules` and `target` folders are skipped.
- **Stories:** `check stories` finds a `built` entry's test when it is a Rust fn marked `#[test]`, `#[tokio::test]` or
  `#[sqlx::test]` anywhere in `*.rs`, inline modules in `src/` included, and fails with the name when the fn is missing
  or marked skipped or ignored (`#[ignore]`, `.skip`, `.todo`, `@pytest.mark.skip`).
- **`dossier check --skip <check>`** (repeatable). The prek hook now passes `--skip boundaries`, which its own
  environment cannot run, so a complete repo no longer fails the hook with `unknown`.
- **Action:** runs from `uv.lock` (`uv run --locked --no-dev`) with a pinned uv version, not a run-time `uvx`
  resolution; CI runs the action on this repo (`uses: $/`, the same-repo form).
- **New check `drift`:** pages declaring `rests_on:` globs (in YAML front matter or a `<!-- rests_on: ... -->` comment)
  are checked against git history for commits after the page's last commit, reporting count and newest commit. Warns by
  default; set `drift: {max_commits: N}` in `dossier.yaml` to exit 1 above `N`. Shared matcher (`drift.parse_rests_on`,
  `drift.commits_after`) can be reused by `decisions.py stale`.
- **New check `reachable`:** a file listed under `parts` that no chain of at most two Markdown or HTML links from
  `README.md` reaches fails and is named. A folder part is reached when the folder or one of its files is linked;
  `AGENTS.md` and `LICENSE*` are exempt.

- `dossier quickstart` (opt-in, for a CI job, never the commit hook) runs the README shell blocks marked
  `<!-- dossier:run -->` line by line; a failing line fails the run and is printed. Unmarked blocks are never run, and a
  marked block must be safe to run (no sudo, no secrets).

## 0.4.0 - 2026-12-21

- **Licence:** code is `MIT OR Apache-2.0` (`LICENSE-MIT`, `LICENSE-APACHE`), docs CC BY 4.0, name and logo reserved
  (`TRADEMARKS.md`); `REUSE.toml` and `reuse lint` in the gate; `brand/` stays out of the sdist.

- **Stricter:** in a repo with `dossier.yaml`, `check front-door` also wants an install and a usage section with a code
  block, a maturity line, and links to WHY.md, ARCHITECTURE.md, SECURITY.md and CONTRIBUTING.md (none for an exempt
  part). A repo without `dossier.yaml` is checked as before.

- `generated:` takes `block: NAME`: only the lines between `<!-- dossier:NAME:start -->` and
  `<!-- dossier:NAME:end -->` are compared, so a table or list inside a README is checked without its own hook.
  `dossier agent-help --commands` prints the usage lines as such a block; this README uses both.

- `check links` also reads image links, reference-style definitions and HTML `href`, `src` and `srcset` targets, and
  the root pages `CONTRIBUTING.md`, `SECURITY.md`, `CHANGELOG.md` and `WHY.md`. A dead target names its file and line.
  A README over 150 lines, or with one section longer than all the others together, adds a warning (never a failure).

- `dossier check stories --format check-result` writes one record per finding: `check` is `stories.<rule>` (for
  example `stories.test-not-found`) and `part` is the file, with the story id (`docs/user-stories.md#US-3`) when the
  finding is about one story. The default and `--json` output are unchanged.

## 0.3.0 - 2026-12-14

- New check `agents`: the paths, `just` recipes and `scripts/` files that `AGENTS.md`, `CLAUDE.md` and nested agent
  files name must exist, each finding with file and line; a nested file with another gate command or `Test layers:` value
  is reported as a warning. `dossier check` runs it with the others, so a repo with a stale agent file now fails.
- Masthead `logo_animated_dark`: an animated logo for dark themes. Without it a `logo_animated` that does not follow the
  colour scheme itself (any WebP or GIF) was also shown to dark-theme readers.

## 0.2.0 - 2026-12-13

- Masthead `uses:` adds static "uses X" badges for ecosystem checkers (tierline, dossier, OmmaScore and others); a new
  `claims` check fails when nothing in the repo's hooks, workflows or recipes runs a named one.
- Added `dossier check --format check-result` for check-result/1 JSON Lines output with the usual exit codes.
- New check `registry` and command `dossier registry`: a README that crates.io or PyPI shows (the `readme` of a
  publishable `Cargo.toml` or `pyproject.toml`) must hold no relative link or image. Name `README.registry.md` as the
  `readme` and `dossier registry --write` generates it from `README.md`, with URLs of the release tag; the check fails
  when it is out of date, so a version bump rewrites it. `--live` (network, opt-in) fails on a dead URL of this
  repository. This repo's PyPI page uses it.

- `dossier masthead` (HQ B-261203-dossier-masthead-improvements): a generated README top block from a `masthead:`
  section of `dossier.yaml`: theme-aware `<picture>` (`logo_dark`, optional `logo_animated` with a static fallback),
  tagline, ci/version/license badges, links row and a `needs.yaml` line. Plain run checks drift (exit 1), `--write`
  rewrites. The Action gets `mode: check | masthead-check | masthead-update`. The repo's own README uses it.

- Brand kit rebuilt with brandforge: the mark is an open amber folder with a sheet and a check; masters hold
  light colours and `brand/generated/` holds the dark variants, the adaptive favicon, PNG and ICO icons, avatars,
  tokens, the manifest and the brand book; `brand/images/` holds the social card, hero and banner. `brandforge check
  --strict` passes with no warnings. The README lockup follows the colour scheme. The artwork and the name are all
  rights reserved by EvoCASLab (the code stays MIT).

## 0.1.1 - 2026-11-26

Ready to go public; no change to the checks.

- Brand kit (`brand/`, `BRAND.md`): folder-with-check mark, lockups, favicon, colours; the dossier's identity part
  points to it.
- `pyproject.toml` declares the license (`MIT`, `LICENSE`).
- The boundaries command runs through uv (`uv run --frozen lint-imports`), so a global `dossier` install can check this
  repo too.
- `just q-bulwark`: the bulwark public-preset scan.

## 0.1.0 - 2026-11-26

Bootstrap release ([D-261126-self-check-bootstrap](docs/decisions/D-261126-self-check-bootstrap.md)).

- `dossier check` with the checks front-door, links, dossier, decisions, stories, freshness, contracts, boundaries;
  text and `--json` output; exit 0 / 1 / 2.
- `dossier new <part>` writes templates that pass their own checks.
- `dossier --version` prints name, version, package and the `dossier.yaml` and JSON schema versions.
- The prek hook id `dossier` and a composite GitHub Action.
