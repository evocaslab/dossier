"""Run the Python and the Rust `dossier` on the corpus and compare them byte for byte.

Corpus: every `tests/fixtures/*/{pass,fail}` folder and this repo, each with every ported check, in the plain,
`--json` and `--format check-result` outputs. Exit code and stdout must be equal. A check is ported when
`PORTED` names it; a new port adds its name here.

Usage: `uv run python scripts/parity.py <path to the Rust binary>`.
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORTED = (
    "dossier",
    "reachable",
    "decisions",
    "boundaries",
    "front-door",
    "freshness",
    "features",
    "placeholders",
    "links",
    "stories",
    "agents",
    "contracts",
    "claims",
    "drift",
    "quality",
    "registry",
    "readme-current",
)
FORMATS: tuple[tuple[str, ...], ...] = ((), ("--json",), ("--format", "check-result"))
TIMEOUT_S = 600


def corpus() -> list[Path]:
    """Return the folders both tools are run on."""
    fixtures = sorted(p for p in (ROOT / "tests" / "fixtures").glob("*/*") if p.name in {"pass", "fail"})
    return [ROOT, *fixtures]


def run(argv: list[str]) -> tuple[int, bytes]:
    """Run one command and return its exit code and standard output."""
    done = subprocess.run(argv, cwd=ROOT, capture_output=True, check=False, timeout=TIMEOUT_S)  # noqa: S603
    return done.returncode, done.stdout


def main() -> int:
    """Compare every case; exit 1 when one differs."""
    if len(sys.argv) != 2:  # noqa: PLR2004 (the program and the binary)
        _ = sys.stderr.write("usage: parity.py <rust binary>\n")
        return 2
    rust = str(Path(sys.argv[1]).resolve())
    python = [sys.executable, "-m", "dossier"]
    cases = 0
    differing: list[str] = []
    for folder in corpus():
        for name in PORTED:
            for output in FORMATS:
                args = ["check", name, "--root", str(folder), *output]
                cases += 1
                expected, actual = run([*python, *args]), run([rust, *args])
                if expected != actual:
                    where = f"{name} {' '.join(output)} on {folder.relative_to(ROOT)}"
                    differing.append(f"{where}\n  python: {expected!r}\n  rust:   {actual!r}")
    for line in differing:
        _ = sys.stdout.write(f"{line}\n")
    _ = sys.stdout.write(f"parity: {cases - len(differing)}/{cases} cases equal\n")
    return 1 if differing else 0


if __name__ == "__main__":
    sys.exit(main())
