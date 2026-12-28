#!/usr/bin/env bash
# Usage: scripts/release.sh X.Y.Z
# Tags vX.Y.Z on an up-to-date, clean `main` and pushes the tag; release.yml then publishes. Run it as
# `just release X.Y.Z`, which runs the gate first. Refuses when the version or its changelog heading is missing, or
# when the latest nightly run on `main` is not green. Needs git and gh (logged in).
set -euo pipefail

die() {
    echo "release refused: $1" >&2
    exit 1
}

version="${1:?usage: scripts/release.sh X.Y.Z}"
[[ "${version}" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || die "'${version}' is not X.Y.Z"

branch="$(git branch --show-current)"
[[ "${branch}" == "main" ]] || die "not on main"
changes="$(git status --porcelain)"
[[ -z "${changes}" ]] || die "the tree is not clean"
git fetch --quiet origin main
head="$(git rev-parse HEAD)"
remote="$(git rev-parse origin/main)"
[[ "${head}" == "${remote}" ]] || die "main differs from origin/main"

grep -qx "version = \"${version}\"" pyproject.toml || die "pyproject.toml does not have version ${version}"
grep -qx "version = \"${version}\"" Cargo.toml || die "Cargo.toml does not have version ${version}"
grep -q "^## ${version//./\\.} - " CHANGELOG.md || die "CHANGELOG.md has no '## ${version} - date' heading"

nightly="$(gh run list --workflow nightly.yml --branch main --status completed --limit 1 \
    --json conclusion --jq '.[0].conclusion')"
[[ "${nightly}" == "success" ]] || die "the latest nightly run on main is not green"

git tag -a "v${version}" -m "v${version}"
git push origin "v${version}"
echo "tagged and pushed v${version}"
