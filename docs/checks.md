# The checks

- `front-door`: README title and opening sentence. In a repo with `dossier.yaml`, also: an install and a usage section
  with a code block (`## Quick start` answers both), a maturity line (`Status: stable`, `beta`, `experimental`, `in use`,
  `archived`, ...; or a repostatus.org badge), and a link to the `reasoning` page (WHY.md or a path in `reasoning.present`), the `design` page (ARCHITECTURE.md or `design.present`), SECURITY.md and CONTRIBUTING.md
  (none for an exempt part; SECURITY and CONTRIBUTING may link the owner's `.github` repository).
- `links`: relative links and anchors in README, ARCHITECTURE and `docs/`.
- `dossier`: every part the kind requires is listed with existing paths, or exempt with a reason.
- `reachable`: every file listed under `parts` is at most two Markdown or HTML links from `README.md`; a folder part
  counts when the folder or one of its files is linked. `AGENTS.md` and `LICENSE*` are exempt (meant for agents and
  hosting, not readers).
- `readme-shape`: README.md is a front page. It warns about more than 100 lines, one section longer than all the others
  together, more than 150 words before the first code block, a sentence that an earlier one already said (nearly the
  same words, more than three lines apart; code, tables and headings are not compared) and a page right under `docs/`
  that is more than two links away. It also warns about icons: a `##` heading with one of the meanings below ends with
  its sign, no heading has two, and no emoji stands in running text. It cannot tell a clear sentence from a
  vague one. With [`readme_shape:`](configuration.md#readme_shape-a-short-readme) in `dossier.yaml` the warnings fail,
  and the repo sets its own line limit.

  | Heading | Sign | Heading | Sign |
  | --- | --- | --- | --- |
  | Install | 📦 | Needs, Requirements | 🧰 |
  | Use, Usage, Quick start | 🚀 | Contributing, Development | 🤝 |
  | Docs, Read on | 📚 | Security | 🔒 |
  | Why | 💡 | Changelog | 📝 |
  | Configuration, Settings | 🔧 | License | 📄 |
  | Use with AI agents | 🤖 | | |

  The sign comes after the word, so a screen reader says the word first. It changes the anchor: `## Install 📦` is
  `#install-` on GitHub, and `links` checks for that.

- `decisions`: records in `docs/decisions/` have the front matter, sections and an options table of 2+ rows.
- `stories`: `docs/user-stories.md` has one keyed yaml block per entry (allowed keys: `schema` integer `1`, `id`, `actor`,
  `goal`, `why`, `status`, `accept` list of `{gwt, test}`, `proof` `{cmd, screen}`, with unknown keys or wrong types
  naming `docs/user-stories.md:LINE:COL`), Given/when/then lines, tests that exist for `built` entries, an exact Index
  and no reused retired id. With `--results FILE` (repeatable, JUnit XML), also checks that every `built` accept line's
  test ran and passed, reporting `N of M lines passed` per story and naming uncounted lines (`failed`, `skipped`,
  `absent`); fails when the story is in `usecases` of a `public: true` feature in `docs/features.yaml`, warns
  otherwise, and returns `unknown` on an unreadable or non-XML file.
- `features`: `docs/features.yaml` (schema 1) has well-formed, unique `f.` ids, texts and statuses; a story id in
  `usecases` exists, and a `built` feature names only `built` stories. It cannot check that the feature works.
- `placeholders`: no page `dossier new` writes (WHY, architecture, decisions, user stories, security, contributing,
  agents) still holds a `<...>` of its template, outside code, HTML comments and `\<` escapes (`<file>` in a
  story's `cmd:` is the command's argument), and no decision page holds a `...` cell; each one left is named with
  file and line.
- `quality`: in a repo that has `docs/quality.md` (or opts in), each `## QA-n` requirement has one keyed yaml block,
  its measure, check reference and links resolve, and the index table is current (`dossier quality --write`). It cannot
  check whether a test means the requirement, whether the number is right, or whether a gate actually ran.
- `freshness`: "Reviewed against the code on DATE" at most 90 days old; WHY.md `Checked on` dates at most 180.
- `drift`: pages carrying `rests_on:` globs (YAML front matter or `<!-- rests_on: ... -->`) whose globs saw git
  commits after the page's last commit, reporting the count and newest commit; warns by default, fails above
  `drift.max_commits` in `dossier.yaml`.
- `contracts`: a `## ` heading of CHANGELOG.md, outside code blocks, names exactly the declared version; `generated:` files (or marked blocks) equal a fresh render.
- `boundaries`: the declared boundary tool (or import-linter) passes.
- `registry`: a README that crates.io or PyPI shows has no relative link or image, and each generated copy is current.
- `claims`: every `uses` badge of the masthead names a checker the repo really runs, and the README block is current.
- `readme-current`: the README blocks named under `readme:` in `dossier.yaml` equal what `dossier readme` writes.
- `agents`: what `AGENTS.md`, `CLAUDE.md` and nested agent files name exists: links and backticked paths, `just`
  recipes, `scripts/` files (executable when run directly). Each finding has file and line. A nested file with another
  gate command or `Test layers:` value is a warning. Names the text attributes to another repo or to `~/`, and paths
  `.gitignore` covers are not checked.

## Safe fixes

`dossier check --fix` writes them, then checks the result; `--diff` prints them as a patch for `git apply` and writes
nothing (the report goes to stderr). A fix is safe when it only rewrites text derived from another source.

| Check | Fix |
| --- | --- |
| `contracts` | a marked `generated:` block gets the declared command's output |
| `claims` | the README masthead block behind `uses` badges is rendered from `dossier.yaml` |
| `readme-current` | the `readme:` blocks of the README are rendered from the repo's facts |
| `quality` | the index of `docs/quality.md` is rendered from its entries |
| `registry` | `README.registry.md` is generated from `README.md` |

Never fixed: a whole `generated:` file (a schema that differs is a contract change to look at), anything that states a
decision or a record (exempt reasons, statuses, dates, `uses` names, thresholds), a check left out with `--skip` or not
named, a file with CR line ends, a file outside the repo. A badge nothing earns is never written, an empty command
output never blanks a block, and a second run changes nothing. Each file is replaced in one step.
