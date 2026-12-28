"""Run the Python and the Rust `dossier` on the corpus and compare them byte for byte.

Corpus: every `tests/fixtures/*/{pass,fail}` folder and this repo, each with every ported check, in the plain,
`--json` and `--format check-result` outputs, plus every ported command (`agent-help`, `masthead`, `readme`,
`quality`, `quickstart`, `registry`, `new`). Exit code, stdout and written files must be equal.

Usage: `uv run python scripts/parity.py <path to the Rust binary>`.
"""

import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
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
CHECK_COMMANDS: tuple[str, ...] = ("masthead", "readme", "quality", "registry")
WRITE_COMMANDS: tuple[str, ...] = ("masthead", "readme", "quality", "registry")
NEW_PARTS: tuple[str, ...] = (
    "dossier",
    "purpose",
    "reasoning",
    "design",
    "contract",
    "trust",
    "help",
    "agents",
)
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
    tool: list[str], args: list[str], work: Path, folder: Path | None = None
) -> tuple[int, bytes, dict[str, bytes]]:
    """Run `<tool> *args` against a throwaway copy of `folder` (or empty dir) and return output plus files."""
    target = work / "repo"
    if folder is not None:
        _ = shutil.copytree(folder, target, symlinks=True)
    else:
        target.mkdir(parents=True, exist_ok=True)
    code, out, _ = run([*tool, *args, "--root", str(target)])
    return code, out, snapshot(target)


@dataclass
class Suite:
    """Accumulator of parity checks between Python and Rust."""

    python: list[str]
    rust: list[str]
    cases: int = 0
    differing: list[str] = field(default_factory=list)

    def pair(self, args: list[str], where: str) -> None:
        """Compare stdout and exit code of one command invocation."""
        self.cases += 1
        expected = run([*self.python, *args])[:2]
        actual = run([*self.rust, *args])[:2]
        if expected != actual:
            self.differing.append(f"{where}\n  python: {expected!r}\n  rust:   {actual!r}")

    def copy(self, args: list[str], where: str, folder: Path | None = None) -> None:
        """Compare exit code, stdout and resulting files on a throwaway copy."""
        self.cases += 1
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp) / "work"
            expected = run_on_copy(self.python, args, work, folder)
            shutil.rmtree(work)
            actual = run_on_copy(self.rust, args, work, folder)
        if expected != actual:
            self.differing.append(f"{where}\n  python: {expected[:2]!r}\n  rust:   {actual[:2]!r}")


def check_corpus(suite: Suite) -> None:
    """Run read-only check commands on the corpus and quickstart on fixtures."""
    for folder in corpus():
        rel = folder.relative_to(ROOT)
        for name in PORTED:
            for output in FORMATS:
                args = ["check", name, "--root", str(folder), *output]
                suite.pair(args, f"{name} {' '.join(output)} on {rel}")
        for cmd in CHECK_COMMANDS:
            suite.pair([cmd, "--root", str(folder)], f"{cmd} on {rel}")
    for folder in fixtures():
        rel = folder.relative_to(ROOT)
        suite.pair(["quickstart", "--root", str(folder)], f"quickstart on {rel}")


def check_writes(suite: Suite) -> None:
    """Run mutating fix and write commands on throwaway copies of fixtures."""
    for folder in fixtures():
        rel = folder.relative_to(ROOT)
        for flag in FIX_FLAGS:
            suite.copy(["check", flag], f"check {flag} on {rel}", folder)
        for cmd in WRITE_COMMANDS:
            suite.copy([cmd, "--write"], f"{cmd} --write on {rel}", folder)


def check_new(suite: Suite) -> None:
    """Run `dossier new` across parts and flags on empty and populated directories."""
    for part in NEW_PARTS:
        for extra in ([], ["--dry-run"], ["--json"]):
            args = ["new", part, *extra]
            suite.copy(args, f"{' '.join(args)} on empty")
    suite.copy(["new", "reasoning", "--slug", "custom-slug"], "new reasoning --slug custom-slug on empty")
    existing = ROOT / "tests" / "fixtures" / "dossier" / "pass"
    for extra in (
        [],
        ["--json"],
        ["--force"],
        ["--dry-run"],
        ["--dry-run", "--force", "--json"],
        ["--force", "--no-force", "--no-dry-run"],
    ):
        args = ["new", "dossier", *extra]
        suite.copy(args, f"{' '.join(args)} on dossier/pass", existing)


def main() -> int:
    """Compare every case; exit 1 when one differs."""
    if len(sys.argv) != 2:  # noqa: PLR2004 (the program and the binary)
        _ = sys.stderr.write("usage: parity.py <rust binary>\n")
        return 2
    suite = Suite(python=[sys.executable, "-m", "dossier"], rust=[str(Path(sys.argv[1]).resolve())])
    for args in (["--version"], ["agent-help"], ["agent-help", "--commands"]):
        suite.pair(args, " ".join(args))
    check_corpus(suite)
    check_writes(suite)
    check_new(suite)
    for line in suite.differing:
        _ = sys.stdout.write(f"{line}\n")
    _ = sys.stdout.write(f"parity: {suite.cases - len(suite.differing)}/{suite.cases} cases equal\n")
    return 1 if suite.differing else 0


if __name__ == "__main__":
    sys.exit(main())
