"""Run the Python and the Rust `dossier` on the corpus and compare them byte for byte.

Corpus: every `tests/fixtures/*/{pass,fail}` folder and this repo, each with every ported check, in the plain,
`--json` and `--format check-result` outputs. Exit code and stdout must be equal. A check is ported when
`PORTED` names it; a new port adds its name here.

Usage: `uv run python scripts/parity.py <path to the Rust binary>`.
"""

import shutil
import subprocess
import sys
import tempfile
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
FIX_FLAGS: tuple[str, ...] = ("--diff", "--fix")
TIMEOUT_S = 600


def fixtures() -> list[Path]:
    """Return the `{pass,fail}` fixture folders."""
    return sorted(p for p in (ROOT / "tests" / "fixtures").glob("*/*") if p.name in {"pass", "fail"})


def corpus() -> list[Path]:
    """Return the folders both tools are run on."""
    return [ROOT, *fixtures()]


def run(argv: list[str]) -> tuple[int, bytes, bytes]:
    """Run one command and return its exit code, standard output and standard error."""
    done = subprocess.run(argv, cwd=ROOT, capture_output=True, check=False, timeout=TIMEOUT_S)  # noqa: S603
    return done.returncode, done.stdout, done.stderr


def snapshot(root: Path) -> dict[str, bytes]:
    """Return `{relative_path: bytes}` for every file under `root`."""
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def run_on_copy(
    tool: list[str], folder: Path, flag: str, work: Path
) -> tuple[int, bytes, bytes, dict[str, bytes]]:
    """Run `check --root <copy> <flag>` on a throwaway copy of `folder` and return output plus files."""
    target = work / "repo"
    _ = shutil.copytree(folder, target, symlinks=True)
    code, out, err = run([*tool, "check", "--root", str(target), flag])
    return code, out, err, snapshot(target)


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
                expected, actual = run([*python, *args])[:2], run([rust, *args])[:2]
                if expected != actual:
                    where = f"{name} {' '.join(output)} on {folder.relative_to(ROOT)}"
                    differing.append(f"{where}\n  python: {expected!r}\n  rust:   {actual!r}")
    for folder in fixtures():
        for flag in FIX_FLAGS:
            with tempfile.TemporaryDirectory() as tmp:
                expected = run_on_copy(python, folder, flag, Path(tmp) / "py")
                actual = run_on_copy([rust], folder, flag, Path(tmp) / "rs")
            cases += 1
            if expected != actual:
                where = f"check {flag} on {folder.relative_to(ROOT)}"
                differing.append(f"{where}\n  python: {expected[:3]!r}\n  rust:   {actual[:3]!r}")
    for line in differing:
        _ = sys.stdout.write(f"{line}\n")
    _ = sys.stdout.write(f"parity: {cases - len(differing)}/{cases} cases equal\n")
    return 1 if differing else 0


if __name__ == "__main__":
    sys.exit(main())
