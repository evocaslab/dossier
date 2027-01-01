---
id: D-261231-code-starts-in-dossier
status: accepted
date: 2026-12-31
reopen_when: two repos outside the family use the README commands
---

# The README tool starts in dossier; `masthead` is only a reserved name

## Context

A tool that keeps a README true to its repo was named masthead. dossier already reads a repo's documents and has
`readme`, `masthead` and `registry` commands. A second code base needs its own gate, releases and users. The name and
brand were first kept in a repository of their own, with no code; on 2027-01-02 the maintainer had it moved here.

## Drivers

- One place to maintain the README checks while they have no outside users.
- The name and brand stay reserved for a later split.

## Considered options

| Option | Fits the drivers | Cost | Hard to undo | Evidence |
| --- | --- | --- | --- | --- |
| **Build in dossier, keep the name and brand in `docs/design/masthead-logo/`** (chosen) | yes | a later move of code | no | `dossier agent-help` of dossier 0.9.0, read 2026-12-31 |
| Build a masthead program now | no: two tools to maintain | a second gate and release | yes, once published | there was no code |

## Decision

In the context of a README tool with no outside users, facing the cost of a second code base, we chose to build it in
dossier over a separate program, to maintain one gate, accepting that a split means moving code later.

## Consequences

- Good: the checks are usable now.
- Bad: there is no `masthead` program or package until a split.

## Confirmation

Review only.

## Sources

- `dossier agent-help` of dossier 0.9.0, read 2026-12-31
