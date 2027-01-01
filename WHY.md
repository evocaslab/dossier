# Why dossier

For maintainers who want a repo's explaining documents to stay present and current, dossier is a CI check that names
each missing or stale part in one line. Unlike a general repo linter, it knows the parts a repo of each kind needs
(purpose, reasoning, design, contract, trust, help, agents) and checks their content form, not only that a file exists.

## In plain words

Imagine handing someone the keys to a house without a welcome note, a map of
the fuse box, or a list of recent repairs. `dossier` is an automated checklist
that makes sure every software project ships with its essential paperwork in
place before anyone gets lost. On every change, it checks that the front-door
README, the notes explaining past decisions, the user stories, the change log,
and every link between them are all present, current, and working. When a page
is missing, broken, or past its review date, it points out the exact gap right
away instead of letting the project's instructions quietly go stale.

## Why use it

- One command covers the README front door, links and anchors, decision records, user stories tied to real test
  names, review dates, the changelog version and import rules.
- Deterministic: no LLM and no network, so the same tree gives the same lines, in CI and in a commit hook.
- `unknown` is never a pass: a missing tool or input is named, not hidden.

## When not to use it

- You only need to know that standard files exist (LICENSE, SECURITY.md): OpenSSF Scorecard or a repo template does it.
- You check external URLs: use lychee; dossier checks only relative links.
- Your docs live in a wiki or a docs site outside the repo.

## Compared with

| Alternative | Best at | Pick it instead when | Checked on |
| --- | --- | --- | --- |
| [OpenSSF Scorecard](https://github.com/ossf/scorecard) | security practices of a repo (branch protection, pinned deps, a security policy, a license), scored 0-10 per check | you need a supply-chain score, not doc content | 2026-12-31 |
| [repolinter](https://github.com/todogroup/repolinter) (TODO Group) | rule sets for files that must exist, with fixes | you already run it; the project is archived | 2026-12-31 |
| [lychee](https://github.com/lycheeverse/lychee) | fast link checks, external URLs included | broken external links are the problem | 2026-12-31 |
| [doing it by hand](https://docs.github.com/en/communities/setting-up-your-project-for-healthy-contributions/about-community-profiles-for-public-repositories), with GitHub's community profile checklist | no new tool | one small repo, reviewed often | 2026-12-31 |

## Decisions

See [docs/decisions/](docs/decisions/).

## Sources

- <https://github.com/ossf/scorecard> and its
  [checks list](https://github.com/ossf/scorecard/blob/main/docs/checks.md), read 2026-12-31
- <https://github.com/todogroup/repolinter> (archived), read 2026-12-31; <https://codeberg.org/damian-buho/repolinter>,
  read 2026-11-26
- <https://github.com/lycheeverse/lychee>, read 2026-12-31
- GitHub's page on community profiles, linked above, read 2026-12-31
- HQ practices `repo-dossier.md`, `docs-checks-in-ci.md`, `tool-pins-and-toolsets.md` (the org's internal practice pages)
