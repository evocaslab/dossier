# Quality: format, lint, types, tests. `q-check` is the gate; .github/workflows/ci.yml runs this recipe.

# Format the code.
[group('quality')]
q-fmt:
    uv run ruff format .
    cargo fmt --all

# Check format and lint rules.
[group('quality')]
q-lint:
    uv run ruff format --check .
    uv run ruff check .

# Type-check with basedpyright (errors fail; warnings are reported).
[group('quality')]
q-types:
    uv run basedpyright

# Run the tests against the built Rust binary.
[group('quality')]
q-test:
    cargo build --locked --quiet
    uv run pytest -q

# The repo checks its own dossier.
[group('quality')]
q-dossier:
    cargo build --locked --quiet
    ./target/debug/dossier check

# needs.yaml is valid and the README needs table is current (evocaslab-needs==0.2.0).
[group('quality')]
q-needs:
    uvx --from evocaslab-needs==0.2.0 needs lint
    uvx --from evocaslab-needs==0.2.0 needs render --check

# Ommascan public-preset scan; needs `ommascan` on PATH and OMMASCAN_RULES (fix findings or record them)
[group('quality')]
q-ommascan:
    ommascan scan static . --rules "${OMMASCAN_RULES:?set OMMASCAN_RULES to the ommascan rules directory}" --preset public --format result

# Audit the GitHub workflows, action.yml and dependabot.yml with zizmor (pinned; offline unless GH_TOKEN is set).
[group('quality')]
q-actions:
    uvx zizmor@1.32.0 .github action.yml

# Every file has a licence and a copyright holder (REUSE.toml).
[group('quality')]
q-reuse:
    uvx reuse@6.2.0 lint

# The Rust crate: format, clippy, unit tests and binary build.
[group('quality')]
q-rust:
    cargo fmt --all --check
    cargo clippy --locked --all-targets -- -D warnings
    cargo test --locked --quiet
    cargo build --locked --quiet

# The gate: sync, lint, needs, reuse, actions, types, Rust, tests, own dossier.
[group('quality')]
q-check:
    uv sync --quiet
    just q-lint
    just q-needs
    just q-reuse
    just q-actions
    just q-types
    just q-rust
    just q-test
    just q-dossier
