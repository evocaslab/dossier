"""Result types shared by every check."""

import json
from dataclasses import dataclass
from enum import StrEnum
from typing import cast

import yaml


class Status(StrEnum):
    """Outcome of one check. `unknown` is never a pass, and neither is `n-a` (nothing to check)."""

    OK = "ok"
    FAIL = "fail"
    UNKNOWN = "unknown"
    NOT_APPLICABLE = "n-a"


@dataclass(frozen=True)
class Finding:
    """One problem found by a check: the rule it broke, the file part it is about and a short reason."""

    rule: str
    part: str
    message: str


@dataclass(frozen=True)
class Result:
    """One line of output: a check name, its status and a short reason, with the findings behind a fail."""

    check: str
    status: Status
    message: str
    findings: tuple[Finding, ...] = ()

    def line(self) -> str:
        """Render as `status check: message`."""
        return f"{self.status.value:<7} {self.check}: {self.message}"


def parse_yaml(text: str) -> object:
    """Parse YAML text: the one boundary where the loader's untyped result becomes `object`."""
    return cast("object", yaml.safe_load(text))


def parse_json(text: str) -> object:
    """Parse JSON text: the one boundary where the untyped result becomes `object`."""
    return cast("object", json.loads(text))


def as_map(value: object) -> dict[object, object] | None:
    """`value` as a mapping, or None: the one place a parsed YAML or JSON mapping gets its type."""
    if isinstance(value, dict):
        return cast("dict[object, object]", value)
    return None


def as_list(value: object) -> list[object] | None:
    """`value` as a list, or None: the one place a parsed YAML or JSON list gets its type."""
    if isinstance(value, list):
        return cast("list[object]", value)
    return None


def dig(data: object, *keys: str) -> object:
    """Follow `keys` down nested mappings; None when a step is missing or not a mapping."""
    for key in keys:
        mapping = as_map(data)
        if mapping is None:
            return None
        data = mapping.get(key)
    return data


def exit_code(results: list[Result]) -> int:
    """0 all ok or n-a, 1 any fail, 2 no fail but an unknown (or nothing selected)."""
    if any(r.status is Status.FAIL for r in results):
        return 1
    if not results or any(r.status is Status.UNKNOWN for r in results):
        return 2
    return 0
