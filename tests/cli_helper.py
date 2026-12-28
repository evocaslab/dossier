"""Run the `dossier` CLI as a subprocess (Rust binary when `DOSSIER_BIN` is set, else Python)."""

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import cast

REPO_ROOT = Path(__file__).resolve().parent.parent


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
    """Return the base argv for `dossier` (`DOSSIER_BIN` if set, else `python -m dossier`)."""
    binary = os.environ.get("DOSSIER_BIN", "").strip()
    if binary:
        path = Path(binary)
        if not path.is_absolute() and ("/" in binary or "\\" in binary):
            path = REPO_ROOT / path
        return [str(path)]
    return [sys.executable, "-m", "dossier"]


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
