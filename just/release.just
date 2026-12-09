# Release: one tag vX.Y.Z publishes the package, the hook rev and the Action (.github/workflows/release.yml).

# Tag and push vX.Y.Z from a clean main after the gate and a green nightly (`just release 1.2.3`)
[group('release')]
release version:
    just q-check
    scripts/release.sh "$1"
