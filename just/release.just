# Release: one tag vX.Y.Z publishes the package, the hook rev and the Action (.github/workflows/release.yml).

# Tag and push vX.Y.Z from a clean main after the gate and a green nightly (`just release 1.2.3`)
[group('release')]
release version:
    just q-check
    just release-dry-run
    scripts/release.sh "$1"

# Build the package and check the upload to PyPI without publishing
[group('release')]
release-dry-run:
    #!/usr/bin/env bash
    set -euo pipefail
    dist="$(mktemp -d)"
    trap 'rm -rf "${dist}"' EXIT
    uv build --out-dir "${dist}"
    uv publish --dry-run --trusted-publishing never "${dist}"/*
