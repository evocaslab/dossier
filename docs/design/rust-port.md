# The Rust port

The port is complete (switched in 0.9.0): `dossier` is one Rust binary (crate `evocaslab-dossier`, in
`crates/dossier/`), packaged for PyPI with `maturin` (`bindings = "bin"`). The output, exit codes and `--json` are
unchanged.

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
| all 17 checks | done |
| `--fix`, `--diff` | done |
| `new`, `masthead`, `readme`, `quality`, `quickstart`, `registry`, `agent-help` | done |
| hook, Action and PyPI wheel (`maturin`, `bindings = "bin"`), removal of the Python code | done |

## Known differences

Parity covers standard output on the corpus. These are not covered and may differ:

- usage errors (exit code 2 in both; the message on standard error differs);
- the text of a parse error inside a message (invalid YAML or TOML);
- `registry --live`, which needs the network.

Before the switch, each needs a corpus case or a line in the release notes.

## Python-only tests and their Rust twins

Tests that call pure functions or inject parameters not exposed on the CLI stay Python-only in `tests/`, each with an equivalent Rust unit test in `crates/dossier/`:

| Python test | Kind | Rust twin |
| --- | --- | --- |
| `tests/test_checks.py::test_exit_code_unknown_is_not_a_pass` | pure function | `crates/dossier/src/model.rs::tests::exit_code_ranks_fail_over_unknown` |
| `tests/test_drift.py::test_parse_rests_on_front_matter_and_comment_skips_fences` | pure function | `crates/dossier/src/checks/drift.rs::tests::parse_rests_on_front_matter_and_comment_skips_fences` |
| `tests/test_drift.py::test_parse_rests_on_single_string_and_absent` | pure function | `crates/dossier/src/checks/drift.rs::tests::parse_rests_on_single_string_and_absent` |
| `tests/test_drift.py::test_matches_glob` | pure function | `crates/dossier/src/checks/drift.rs::tests::matches_glob_cases` |
| `tests/test_fix.py::test_an_output_that_would_blank_or_break_a_block_is_refused` | pure function | `crates/dossier/src/checks/contracts.rs::tests::with_block_refuses_blank_or_breaking_output` |
| `tests/test_quickstart.py::test_marked_block_is_parsed` | pure function | `crates/dossier/src/quickstart.rs::tests::marked_and_unmarked_blocks` |
| `tests/test_quickstart.py::test_unmarked_block_is_never_collected` | pure function | `crates/dossier/src/quickstart.rs::tests::marked_and_unmarked_blocks` |
| `tests/test_quickstart.py::test_marker_inside_a_fence_is_documentation_not_a_marker` | pure function | `crates/dossier/src/quickstart.rs::tests::skips_marker_inside_fence` |
| `tests/test_quickstart.py::test_comments_blanks_prompts_and_continuations` | pure function | `crates/dossier/src/quickstart.rs::tests::comments_blanks_prompts_and_continuations` |
| `tests/test_quickstart.py::test_blank_line_between_marker_and_fence_is_fine` | pure function | `crates/dossier/src/quickstart.rs::tests::comments_blanks_prompts_and_continuations` |
| `tests/test_quickstart.py::test_marker_without_a_block_is_an_error` | pure function | `crates/dossier/src/quickstart.rs::tests::parse_errors_name_line_or_unclosed` |
| `tests/test_quickstart.py::test_non_shell_block_is_an_error` | pure function | `crates/dossier/src/quickstart.rs::tests::rejects_non_shell_language` |
| `tests/test_quickstart.py::test_unclosed_block_is_an_error` | pure function | `crates/dossier/src/quickstart.rs::tests::parse_errors_name_line_or_unclosed` |
| `tests/test_quickstart.py::test_timeout_fails` | timeout parameter | `crates/dossier/src/quickstart.rs::tests::timeout_fails` |
| `tests/test_registry.py::test_every_link_form_is_found_and_code_is_skipped` | pure function | `crates/dossier/src/checks/registry.rs::tests::every_link_form_is_found_and_code_is_skipped` |
| `tests/test_registry.py::test_probe_reports_dead_and_unasked` | injected HTTP status | `crates/dossier/src/checks/registry.rs::tests::probe_reports_dead_and_unasked` |
| `tests/test_registry.py::test_probe_skips_missing_readmes_and_unknown_repositories` | injected HTTP status | `crates/dossier/src/checks/registry.rs::tests::probe_skips_missing_readmes_and_unknown_repositories` |
| `tests/test_registry.py::test_probe_filters_and_deduplicates_urls` | injected HTTP status | `crates/dossier/src/checks/registry.rs::tests::probe_filters_and_deduplicates_urls` |
| `tests/test_registry.py::test_probe_classifies_http_statuses` | injected HTTP status | `crates/dossier/src/checks/registry.rs::tests::probe_classifies_http_statuses` |
| `tests/test_registry.py::test_probe_reports_transport_error_as_zero` | injected HTTP status | `crates/dossier/src/checks/registry.rs::tests::probe_reports_transport_error_as_zero` |
| `tests/test_registry.py::test_probe_asks_again_after_a_transient_answer` | injected HTTP status | `crates/dossier/src/checks/registry.rs::tests::probe_asks_again_after_a_transient_answer` |
