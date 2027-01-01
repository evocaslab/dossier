"""Run the `dossier` CLI as a subprocess (default `target/debug/dossier`, or `DOSSIER_BIN`)."""

import json
import os
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import cast

REPO_ROOT = Path(__file__).resolve().parent.parent
PACKAGE = "evocaslab-dossier"
__version__: str = str(
    cast(
        "dict[str, object]",
        tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"],
    )["version"]
)
CHECKS: tuple[str, ...] = (
    "front-door",
    "links",
    "dossier",
    "reachable",
    "readme-shape",
    "decisions",
    "stories",
    "features",
    "placeholders",
    "quality",
    "freshness",
    "drift",
    "contracts",
    "boundaries",
    "registry",
    "claims",
    "readme-current",
    "agents",
)
PARTS: tuple[str, ...] = (
    "dossier",
    "purpose",
    "reasoning",
    "design",
    "contract",
    "trust",
    "help",
    "agents",
)


def parse_json(text: str) -> object:
    """Parse JSON text into standard Python values."""
    return cast("object", json.loads(text))


def as_map(value: object) -> dict[object, object] | None:
    """Return `value` as a dict when it is one."""
    if isinstance(value, dict):
        return cast("dict[object, object]", value)
    return None


def as_list(value: object) -> list[object] | None:
    """Return `value` as a list when it is one."""
    if isinstance(value, list):
        return cast("list[object]", value)
    return None


@dataclass(frozen=True)
class CliResult:
    """Result of one `dossier` CLI invocation."""

    exit_code: int
    stdout: str
    stderr: str

    @property
    def output(self) -> str:
        """Return combined standard output and standard error."""
        return self.stdout + self.stderr


def dossier_argv() -> list[str]:
    """Return the base argv for `dossier` (`DOSSIER_BIN` if set, else `target/debug/dossier`)."""
    binary = os.environ.get("DOSSIER_BIN", "").strip()
    if not binary:
        return [str(REPO_ROOT / "target" / "debug" / "dossier")]
    path = Path(binary)
    if not path.is_absolute() and ("/" in binary or "\\" in binary):
        path = REPO_ROOT / path
    return [str(path)]


def run_cli(*args: str, cwd: Path | None = None, env: dict[str, str] | None = None) -> CliResult:
    """Run `dossier` with `args` as a subprocess and return exit code, stdout, and stderr."""
    run_env = os.environ.copy() if env is None else env
    done = subprocess.run(  # noqa: S603 - fixed CLI argv in test helper
        [*dossier_argv(), *args],
        cwd=cwd or REPO_ROOT,
        env=run_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return CliResult(exit_code=done.returncode, stdout=done.stdout, stderr=done.stderr)


def check_one(name: str, root: Path, *, cwd: Path | None = None) -> tuple[str, str, int]:
    """Run `dossier check <name> --root <root> --json` and return `(status, message, exit_code)`."""
    res = run_cli("check", name, "--root", str(root), "--json", cwd=cwd)
    data = cast("dict[str, object]", json.loads(res.stdout))
    results = cast("list[object]", data["results"])
    assert len(results) == 1, res.stdout
    row = cast("dict[str, object]", results[0])
    return str(row["status"]), str(row["message"]), res.exit_code
