# The Rust port

`dossier` moves from Python to one Rust binary (crate `evocaslab-dossier`, in `crates/dossier/`). The output must not
change: the same findings, exit codes and `--json`.

## Method: kind by kind, behind the same command line

The checks are ported one group at a time. Until the switch, the Python package is the product and the reference.

- `just q-rust` (part of `just q-check`) builds the binary and runs `scripts/parity.py`: both tools on this repo and on
  every `tests/fixtures/*/{pass,fail}` folder, for every ported check, in the plain, `--json` and
  `--format check-result` outputs; exit code and standard output must be equal byte for byte.
- A check without a Rust function is `unknown` in the binary, never a pass.
- A change to a ported check changes both implementations in one pull request; parity fails otherwise.

One step for everything was not taken: the Python code grows while the port is open, so a long-lived branch would drift.

## State

| Part | Rust |
| --- | --- |
| `check` options `--root`, `--json`, `--format`, `--skip`, `--version` | done |
| `dossier`, `reachable`, `decisions`, `boundaries`, `front-door`, `freshness`, `features`, `placeholders`, `links`, `stories`, `agents`, `quality`, `registry`, `readme-current` | done |
| the other 3 checks, `--fix`, `--diff` | open |
| `new`, `masthead`, `readme`, `quality`, `quickstart`, `registry`, `agent-help` | open |
| hook, Action and PyPI wheel (`maturin`, `bindings = "bin"`), removal of the Python code | last, one release |

## Known differences

Parity covers standard output on the corpus. These are not covered and may differ:

- usage errors (exit code 2 in both; the message on standard error differs);
- the text of a parse error inside a message (invalid YAML or TOML).

Before the switch, each needs a corpus case or a line in the release notes.
