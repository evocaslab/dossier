# User stories: dossier

Reviewed against the code on 2026-12-28.

One entry per goal a person or agent reaches with dossier, the Given/When/Then lines that confirm it, and the test
and command that prove it. Status: `built` (every line names a test that exists), `partial`, `planned`, `gap`.

## Index

| Id | Goal | Actor | Status |
| --- | --- | --- | --- |
| US-1 | see which dossier parts fail | maintainer | built |
| US-2 | read the results in a script | CI job or agent | built |
| US-3 | start the missing files | maintainer of a new repo | built |
| US-4 | know the version and schemas | consumer pinning the tool | built |
| US-5 | run it as a hook or an Action | consumer repo | partial |
| US-6 | keep the README masthead in step with dossier.yaml | maintainer | built |
| US-7 | publish a README with no dead link on a package registry | maintainer | built |
| US-8 | find stale paths and commands in agent files | maintainer | built |
| US-9 | keep a generated block inside a page current | maintainer | built |
| US-10 | check a private repo against a smaller set | maintainer | built |
| US-11 | repair derived text without a hand edit | maintainer | built |
| US-12 | keep README blocks in step with the repo | maintainer | built |
| US-13 | never publish a feature that is not built | maintainer | built |
| US-14 | index stories and features and trace items against them | maintainer or CI job | built |

## US-1: see which dossier parts fail

```yaml
schema: 1
id: US-1
actor: maintainer
goal: see which dossier parts fail
why: so that a gap is fixed before it is merged
status: built
accept:
  - gwt: Given a percent-encoded fragment, when links checks it, then it matches the decoded heading anchor.
    test: test_encoded_heading_fragment
  - gwt: Given a review date only inside a code example, when freshness runs, then the result is unknown.
    test: test_fenced_review_date_is_ignored
  - gwt: Given a repo whose parts all pass, when dossier check runs, then it prints one line per check and a summary line, and exits 0.
    test: test_cli_pass_exit_0_one_line_per_check
  - gwt: Given a repo with a failing part, when dossier check runs, then it exits 1.
    test: test_cli_fail_exit_1
  - gwt: Given a check that cannot tell, when dossier check runs, then it says unknown and exits 2.
    test: test_cli_unknown_exit_2
  - gwt: Given a dead image, reference-style, HTML href, src or srcset target, or one in CONTRIBUTING, SECURITY, CHANGELOG or WHY, when dossier check links runs, then it fails and names the file and line.
    test: test_links_dead_target_in_each_form_names_file_and_line
  - gwt: Given a link written inside inline code or a fenced block, when dossier check links runs, then it is not checked.
    test: test_links_in_code_are_not_checked
  - gwt: Given a link to a file outside the repo, when dossier check links runs, then it fails even if the file exists.
    test: test_links_refuse_a_file_outside_the_repo
  - gwt: Given a README that is long, slow to its first command, repeats itself and leaves a docs page unlinked, when dossier check readme-shape runs, then it passes with a warning for each.
    test: test_readme_shape_warns_by_default
  - gwt: Given readme_shape with strict, when the README has such a warning, then dossier check readme-shape fails and names it.
    test: test_readme_shape_strict_fails_with_each_rule
  - gwt: Given a max_lines that an earlier commit had lower, when dossier check readme-shape runs, then it fails.
    test: test_readme_shape_limit_may_only_go_down
  - gwt: Given a built story naming a Rust test inline in src/ or a skipped or ignored test, when dossier check stories runs, then the inline one passes and the skipped one fails with its name.
    test: test_stories_skipped_or_ignored_test_fails_with_name
  - gwt: Given a story yaml block with an unknown key or a wrong type, when dossier check stories runs, then it fails and names docs/user-stories.md:LINE:COL.
    test: test_stories_unknown_key_and_wrong_type_name_position
  - gwt: Given JUnit XML results with passed, skipped and absent tests for three built lines, when dossier check stories --results runs, then it reports 1 of 3 lines passed and names the other two.
    test: results_reports_passed_skipped_and_absent
  - gwt: Given a file listed under parts that no chain of at most two links from README.md reaches, when dossier check reachable runs, then it fails and names the file.
    test: test_reachable_three_links_away_fails_and_names_file
  - gwt: Given a folder part, when the folder or one of its files is linked from README.md, then reachable counts it as reached.
    test: test_reachable_folder_part_reached_by_folder_or_file_link
  - gwt: Given AGENTS.md or LICENSE listed as a part and linked nowhere, when dossier check reachable runs, then it says n-a, as nothing has to be reached.
    test: test_reachable_agents_and_license_are_exempt
  - gwt: Given a docs/quality.md whose requirement breaks a rule, when dossier check quality runs, then it fails and names the requirement and the rule.
    test: test_quality_each_rule_fails
  - gwt: Given a manual check dated in the future, when quality runs, then it reports manual-age.
    test: test_quality_manual_check_age
  - gwt: Given a repo without docs/quality.md that did not opt in, when dossier check quality runs, then it says n-a, not a pass.
    test: test_quality_opt_in
  - gwt: Given a check with nothing to apply to, when dossier check runs in any format, then it says n-a with the reason and the exit code is 0.
    test: test_check_with_nothing_to_apply_to_is_not_a_pass
  - gwt: Given --skip, when dossier check runs, then the summary line counts the checks not run and each is named with its reason.
    test: test_summary_line_counts_what_did_not_run
proof:
  cmd: uv run dossier check
```

## US-2: read the results in a script

```yaml
schema: 1
id: US-2
actor: CI job or agent
goal: read the results in a script
why: so that a dashboard or a bot can act on each line
status: built
accept:
  - gwt: Given any repo, when dossier check --json runs, then it prints the schema version, the tool, the exit code and one result per check.
    test: test_cli_json
  - gwt: Given a repo, when dossier check --format check-result runs, then stdout has one check-result/1 JSON record per check and the exit code is unchanged.
    test: test_cli_check_result
  - gwt: Given --skip, when dossier check --format check-result runs, then each skipped check has an info record with the reason.
    test: test_skipped_check_has_an_info_record_with_the_reason
  - gwt: Given --skip, when dossier check --json runs, then the skipped list names each check and its reason.
    test: test_skipped_check_is_listed_in_json
  - gwt: Given a stories page with problems, when dossier check stories --format check-result runs, then each finding is its own record with check stories.<rule> and a file part naming the story.
    test: test_cli_check_result_names_rule_and_part_per_finding
  - gwt: Given both --format check-result and --json, when dossier check runs, then it exits 2 with a usage error.
    test: test_cli_check_result_with_json_is_usage_error
proof:
  cmd: uv run dossier check --json
```

## US-3: start the missing files

```yaml
schema: 1
id: US-3
actor: maintainer of a new repo
goal: start the missing files
why: so that the first dossier passes its own checks
status: built
accept:
  - gwt: Given an empty repo, when dossier new runs for a part, then it writes the files, and a second run keeps them and exits 1.
    test: test_new_writes_then_keeps
  - gwt: Given a bare repo, when dossier new runs for every part and then dossier check, then only placeholders fails, and once they are filled in no check fails.
    test: test_runs_in_a_bare_temp_repo
  - gwt: Given the identity part, when dossier new runs, then it refuses with exit 2.
    test: test_new_refuses_untemplated_part
proof:
  cmd: uv run dossier new purpose --root /tmp/demo
```

## US-4: know the version and schemas

```yaml
schema: 1
id: US-4
actor: consumer pinning the tool
goal: know the version and schemas
why: so that a pin and a dossier.yaml can be matched
status: built
accept:
  - gwt: Given the installed tool, when dossier --version runs, then it prints the name, version, package and both schema versions.
    test: test_version_prints_name_version_package_schema
proof:
  cmd: uv run dossier --version
```

## US-5: run it as a hook or an Action

```yaml
schema: 1
id: US-5
actor: consumer repo
goal: run it as a hook or an Action
why: so that the check gates commits and pull requests
status: partial
accept:
  - gwt: Given a repo that lists the dossier hook id, when a commit is made, then dossier check runs and a fail stops the commit.
  - gwt: Given a workflow that uses the Action at a tag's SHA, when it runs, then it fails the job on a fail or an unknown.
proof:
  cmd: prek run dossier --all-files
```

## US-6: keep the README masthead in step with dossier.yaml

```yaml
schema: 1
id: US-6
actor: maintainer
goal: keep the README masthead in step with dossier.yaml
why: so that the logo, badges and links are written once and never drift
status: built
accept:
  - gwt: Given a missing registry package name or malformed badge repository, when masthead runs, then it identifies the invalid setting.
    test: test_bad_masthead_config_names_the_fix
  - gwt: Given a masthead with logo and logo_dark, when it is written, then the README has a picture with a dark source and the light img.
    test: test_dark_logo_is_a_picture_with_a_dark_source
  - gwt: Given a dark animated logo, when the block is written, then dark themes get it before the light one.
    test: test_dark_animation_is_matched_before_the_light_one
  - gwt: Given a README that differs from its masthead, when `dossier masthead` runs, then it exits 1 and `--write` fixes it.
    test: test_cli_check_and_write_exit_codes
  - gwt: Given a `uses` tool that a hook or workflow runs, when the block is written, then it has a "uses X" badge.
    test: test_a_wired_uses_badge_is_written_and_passes
  - gwt: Given a `uses` tool that nothing in the repo runs, when checked or written, then it fails and nothing is written.
    test: test_an_unwired_uses_badge_is_refused
proof:
  cmd: uv run dossier masthead
```

## US-7: publish a README with no dead link on a package registry

```yaml
schema: 1
id: US-7
actor: maintainer
goal: publish a README with no dead link on a package registry
why: so that the logo and links on crates.io and PyPI resolve
status: built
accept:
  - gwt: Given a Cargo member inheriting a README, when registry runs, then it resolves the path from the workspace root.
    test: test_inherited_readme_uses_workspace_root
  - gwt: Given a published README with a relative target, when the check runs, then it fails and names file and line.
    test: test_fail_names_file_and_line
  - gwt: Given a generated copy that differs from its source, when the check runs, then it fails and `--write` fixes it.
    test: test_stale_copy_fails_and_write_repairs_it
  - gwt: Given both `--write` and `--live`, when registry runs, then it rejects the flags before writing.
    test: test_registry_rejects_write_with_live
  - gwt: Given a dead URL of the repository, when `--live` asks it, then the line fails; an unanswered one is unknown.
    test: probe_reports_dead_and_unasked
proof:
  cmd: uv run dossier registry
```

## US-8: find stale paths and commands in agent files

```yaml
schema: 1
id: US-8
actor: maintainer
goal: find stale paths and commands in agent files
status: built
accept:
  - gwt: Given an agent file naming a missing path, recipe and script, when the check runs, then each has file and line.
    test: test_fail_fixture_names_each_finding_with_file_and_line
  - gwt: Given a nested file with another gate command, when the check runs, then it warns and does not fail.
    test: test_another_gate_command_in_a_nested_file_is_a_warning
proof:
  cmd: uv run dossier check agents
```

## US-9: keep a generated block inside a page current

```yaml
schema: 1
id: US-9
actor: maintainer
goal: keep a generated block inside a page current
why: so that a command table in a README does not drift from the CLI
status: built
accept:
  - gwt: Given a block that differs from the command's output, when the check runs, then it fails and names the file and block.
    test: test_generated_block_drift_names_file_and_block
  - gwt: Given a page without both marker lines, when the check runs, then it fails.
    test: test_generated_block_missing_marker_fails
proof:
  cmd: uv run dossier check contracts
```

## US-10: check a private repo against a smaller set

```yaml
schema: 1
id: US-10
actor: maintainer
goal: check a private repo against a smaller set
why: so that a private repo is asked only for what its maintainer and agents use
status: built
accept:
  - gwt: Given a User guide with a code sample, when front-door runs, then it still requires a run section.
    test: test_user_guide_is_not_a_run_section
  - gwt: Given a recovery page with a space in its name, when front-door runs, then a percent-encoded link reaches it.
    test: test_encoded_recovery_link
  - gwt: Given a private service with profile internal and a linked recovery page, when the dossier and front-door checks run, then both pass.
    test: test_internal_service_passes
  - gwt: Given that service without a recovery link, when dossier check front-door runs, then it fails and names the recovery part.
    test: test_internal_service_without_recovery_link_fails
  - gwt: Given a dossier.yaml without the profile key, when the checks run, then they behave as before and recovery is an unknown part.
    test: test_without_profile_key_behaves_as_before
proof:
  cmd: uv run dossier check dossier
```

## US-11: repair derived text without a hand edit

```yaml
schema: 1
id: US-11
actor: maintainer
goal: repair derived text without a hand edit
why: so that a stale generated part costs one command and nothing written by hand changes
status: built
accept:
  - gwt: Given stale derived parts, when dossier check --fix runs, then they are rewritten and a whole generated file is left alone.
    test: test_fix_writes_each_safe_fix_and_leaves_the_rest
  - gwt: Given a fixed repo, when dossier check --fix runs again, then no file changes.
    test: test_a_second_run_changes_nothing
  - gwt: Given parts that are current, when dossier check --fix runs, then no file is rewritten.
    test: test_current_files_are_untouched
  - gwt: Given stale derived parts, when dossier check --diff runs, then it prints a patch that git applies and writes nothing.
    test: test_diff_prints_a_patch_that_applies_and_writes_nothing
  - gwt: Given a check left out or not named, when dossier check --fix runs, then its parts are not fixed.
    test: test_skipped_and_unselected_checks_are_never_fixed
proof:
  cmd: uv run pytest -q tests/test_fix.py
```

## US-12: keep README blocks in step with the repo

```yaml
id: US-12
actor: maintainer
goal: keep README blocks in step with the repo
why: so that the front page stays true to the repo
status: built
accept:
  - gwt: Given a README with the install markers, when `dossier readme --write` runs, then the block names the package and version
    test: test_install_names_package_and_version
  - gwt: Given a stale block, when `dossier readme` runs and then writes, then it fails first and `--fix` has nothing left
    test: test_fix_and_command_write_the_blocks
```

## US-13: never publish a feature that is not built

```yaml
id: US-13
actor: maintainer
goal: never publish a feature that is not built
status: built
accept:
  - gwt: Given features that are not public, not built or resting on a partial story, when the block is written, then none of them appears
    test: test_features_block_shows_only_public_built_features
```

## US-14: index stories and features and trace items against them

```yaml
schema: 1
id: US-14
actor: maintainer or CI job
goal: index stories and features and trace items against them
why: so that work items stay linked to real stories and features and stale story blocks are flagged
status: built
accept:
  - gwt: Given a repo with stories, retired ids and features, when dossier index --json runs, then it lists each id with its file and line and exits 0.
    test: test_index_lists_stories_retired_and_features_with_file_and_line
  - gwt: Given an items JSON file naming an unknown, a retired and a valid id, when dossier trace runs, then it reports fail, warn and pass for them.
    test: test_trace_unknown_retired_and_valid_ids
  - gwt: Given a diff that touches one story and an item affecting an unchanged story, when dossier trace --diff runs, then it warns without a Story-unchanged trailer and passes with one.
    test: test_trace_diff_warns_unless_story_unchanged_trailer
  - gwt: Given an unreadable items file, missing story page or bad diff range, when dossier trace runs, then it exits 2.
    test: test_trace_unknown_errors_exit_2
proof:
  cmd: uv run pytest -q tests/test_trace.py
```

## Retired

None.
