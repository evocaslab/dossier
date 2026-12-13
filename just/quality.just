# Quality: format, lint, types, tests. `q-check` is the gate; .github/workflows/ci.yml runs this recipe.

# Format the code.
[group('quality')]
q-fmt:
    uv run ruff format .

# Check format and lint rules.
[group('quality')]
q-lint:
    uv run ruff format --check .
    uv run ruff check .

# Type-check with basedpyright (errors fail; warnings are reported).
[group('quality')]
q-types:
    uv run basedpyright

# Run the tests.
[group('quality')]
q-test:
    uv run pytest -q

# The repo checks its own dossier (import layers included).
[group('quality')]
q-dossier:
    uv run dossier check

# needs.yaml is valid and the README needs table is current (evocaslab-needs==0.1.2).
[group('quality')]
q-needs:
    uvx --from evocaslab-needs==0.1.2 needs lint
    uvx --from evocaslab-needs==0.1.2 needs render --check

# Bulwark public-preset scan; needs `bulwark` on PATH and BULWARK_RULES (fix findings or record them)
[group('quality')]
q-bulwark:
    bulwark scan static . --rules "${BULWARK_RULES:?set BULWARK_RULES to the bulwark rules directory}" --preset public --format result

# Audit the GitHub workflows, action.yml and dependabot.yml with zizmor (pinned; offline unless GH_TOKEN is set).
[group('quality')]
q-actions:
    uvx zizmor@1.32.0 .github action.yml

# The gate: sync, lint, needs, actions, types, tests, own dossier.
[group('quality')]
q-check:
    uv sync --quiet
    just q-lint
    just q-needs
    just q-actions
    just q-types
    just q-test
    just q-dossier
