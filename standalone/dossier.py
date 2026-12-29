#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["evocaslab-dossier==0.10.0"]
# ///
"""The dossier CLI as one self-contained file: copy it anywhere, run `uv run --script dossier.py check`.

The pin is the release version (a test keeps it equal to pyproject.toml); no install step.
"""

import shutil
import subprocess
import sys


def main() -> int:
    """Run the installed `dossier` binary with the script's arguments."""
    binary = shutil.which("dossier")
    if binary is None:
        _ = sys.stderr.write("dossier binary not found in script environment\n")
        return 2
    return subprocess.run([binary, *sys.argv[1:]], check=False).returncode  # noqa: S603


if __name__ == "__main__":
    raise SystemExit(main())
