from __future__ import annotations

import json
from dataclasses import asdict, fields
from math import isfinite
from pathlib import Path

from geolint_core import (
    ExecutionControl,
    ExecutionProfile,
    InvalidValidationRequestError,
    ResourceBudget,
)

_PROFILE_SIZE_LIMIT = 1_048_576
_ARCHIVE_FIELD = "max_archive_uncompressed_bytes"
_CORE_ARCHIVE_FIELD = "max_expanded_archive_bytes"
_BUDGET_FIELDS = frozenset(field.name for field in fields(ResourceBudget))
_PROFILE_BUDGET_FIELDS = (_BUDGET_FIELDS - {_CORE_ARCHIVE_FIELD}) | {_ARCHIVE_FIELD}


class ExecutionProfileError(Exception):
    """The CLI execution policy is invalid."""


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate profile field.")
        result[key] = value
    return result


def _reject_constant(_value: str) -> object:
    raise ValueError("Non-finite JSON number.")


def _positive_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _positive_number(value: object) -> bool:
    if not isinstance(value, int | float) or isinstance(value, bool) or value <= 0:
        return False
    try:
        return isfinite(value)
    except OverflowError:
        return False


def _profile_values(path: Path) -> tuple[dict[str, int], float]:
    try:
        with path.open("rb") as stream:
            source = stream.read(_PROFILE_SIZE_LIMIT + 1)
    except OSError as error:
        raise ExecutionProfileError("Execution Profile could not be read.") from error
    if len(source) > _PROFILE_SIZE_LIMIT:
        raise ExecutionProfileError("Execution Profile is invalid.")
    try:
        document = json.loads(
            source,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except (UnicodeError, ValueError, RecursionError) as error:
        raise ExecutionProfileError("Execution Profile is invalid.") from error
    if not isinstance(document, dict) or set(document) != {
        "execution_profile_schema_version",
        "resource_budget",
        "execution_control",
    }:
        raise ExecutionProfileError("Execution Profile is invalid.")
    if (
        type(document["execution_profile_schema_version"]) is not int
        or document["execution_profile_schema_version"] != 1
    ):
        raise ExecutionProfileError("Execution Profile is invalid.")
    budget = document["resource_budget"]
    control = document["execution_control"]
    if (
        not isinstance(budget, dict)
        or set(budget) != _PROFILE_BUDGET_FIELDS
        or not isinstance(control, dict)
        or set(control) != {"max_elapsed_seconds"}
        or not all(_positive_integer(value) for value in budget.values())
        or not _positive_number(control["max_elapsed_seconds"])
    ):
        raise ExecutionProfileError("Execution Profile is invalid.")
    values = {str(key): int(value) for key, value in budget.items()}
    values[_CORE_ARCHIVE_FIELD] = values.pop(_ARCHIVE_FIELD)
    return values, float(control["max_elapsed_seconds"])


def effective_execution_profile(
    path: Path | None,
    limits: list[str],
    max_elapsed_seconds: str | None,
) -> ExecutionProfile:
    if path is None:
        default = ExecutionProfile.default()
        values = asdict(default.resource_budget)
        deadline = default.execution_control.max_elapsed_seconds
    else:
        values, deadline = _profile_values(path)

    overrides: dict[str, int] = {}
    for override in limits:
        field, separator, raw_value = override.partition("=")
        if (
            not separator
            or field not in _PROFILE_BUDGET_FIELDS
            or field in overrides
            or not raw_value.isascii()
            or not raw_value.isdecimal()
        ):
            raise ExecutionProfileError("Resource Budget override is invalid.")
        try:
            value = int(raw_value)
        except ValueError as error:
            raise ExecutionProfileError("Resource Budget override is invalid.") from error
        if not _positive_integer(value):
            raise ExecutionProfileError("Resource Budget override is invalid.")
        overrides[field] = value
    if _ARCHIVE_FIELD in overrides:
        overrides[_CORE_ARCHIVE_FIELD] = overrides.pop(_ARCHIVE_FIELD)
    try:
        if max_elapsed_seconds is not None:
            deadline = float(max_elapsed_seconds)
        control = ExecutionControl(deadline)
    except (InvalidValidationRequestError, ValueError, OverflowError) as error:
        raise ExecutionProfileError("Execution Profile or override is invalid.") from error

    # Overrides apply before the budget exists, so they can repair an inconsistent profile.
    try:
        budget = ResourceBudget(**(values | overrides))
    except InvalidValidationRequestError as error:
        if error.code == "inconsistent_resource_budget":
            raise ExecutionProfileError(
                "Execution Profile has inconsistent resource limits."
            ) from error
        raise ExecutionProfileError("Execution Profile or override is invalid.") from error
    return ExecutionProfile(budget, control)
