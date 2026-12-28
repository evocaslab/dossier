"""The crate's layers (ARCHITECTURE.md): a lower layer never names a module of a higher one.

Run by the gate and, through `boundaries:` in dossier.yaml, by `dossier check`.
"""

import re
from pathlib import Path
from typing import cast

import pytest

SRC = Path(__file__).resolve().parent.parent / "crates" / "dossier" / "src"
# `crate::name`, or `crate::{a, b::c}`.
_USE = re.compile(r"\bcrate::(\{[^;]*?\}|\w+)")
ENTRY = frozenset({"cli"})
# `fix`, `scaffold` and `quickstart` are used by the command line only.
TOP = frozenset({"fix", "scaffold", "quickstart"})


def _layer_names(path: Path) -> set[str]:
    """Every crate module name `path` mentions after `crate::`."""
    found: set[str] = set()
    for group in cast("list[str]", _USE.findall(path.read_text(encoding="utf-8"))):
        found.update(cast("list[str]", re.findall(r"\w+", group)))
    return found


def _relative(path: Path) -> str:
    return path.relative_to(SRC).as_posix()


def _forbidden(path: Path) -> frozenset[str]:
    relative = _relative(path)
    if relative in {"cli.rs", "lib.rs", "main.rs"} or relative.startswith("bin/"):
        return frozenset()
    if relative in {"fix.rs", "scaffold.rs", "checks/mod.rs"}:
        return ENTRY
    if relative.startswith("checks/") or relative == "quickstart.rs":
        return ENTRY | TOP
    return ENTRY | TOP | {"checks"}


@pytest.mark.parametrize("path", sorted(SRC.rglob("*.rs")), ids=_relative)
def test_no_module_imports_a_higher_layer(path: Path) -> None:
    assert not _layer_names(path) & _forbidden(path)
