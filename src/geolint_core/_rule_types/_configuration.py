from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, fields
from math import isfinite
from typing import TYPE_CHECKING, ClassVar, cast, get_args, get_type_hints

from geolint_core._diagnostics import _Diagnostic

if TYPE_CHECKING:
    from _typeshed import DataclassInstance

    from geolint_core._rule_types._rule_type import _RuleType


@dataclass(frozen=True)
class _Rejection:
    code: str
    message: str


@dataclass(frozen=True)
class _Name:
    missing: _Rejection
    invalid: _Rejection
    value_type: ClassVar[object] = str


@dataclass(frozen=True)
class _LayerName(_Name):
    pass


@dataclass(frozen=True)
class _FieldName(_Name):
    pass


@dataclass(frozen=True)
class _NameList:
    missing: _Rejection
    invalid: _Rejection
    invalid_item: _Rejection
    duplicate_item: _Rejection
    # Absent fields are otherwise also reported as invalid values; required_layers
    # historically reports only that its layers are missing.
    checked_when_missing: bool = True
    value_type: ClassVar[object] = tuple[str, ...]


@dataclass(frozen=True)
class _Choice:
    missing: _Rejection
    invalid: _Rejection
    choices: frozenset[str]
    value_type: ClassVar[object] = str


@dataclass(frozen=True)
class _PositiveFiniteNumber:
    missing: _Rejection
    invalid: _Rejection
    value_type: ClassVar[object] = float


_Specification = _Name | _NameList | _Choice | _PositiveFiniteNumber


def configuration_specifications(
    configuration: type[DataclassInstance],
) -> tuple[tuple[str, _Specification], ...]:
    annotations = get_type_hints(configuration, include_extras=True)
    specifications: list[tuple[str, _Specification]] = []
    for configuration_field in fields(configuration):
        (specification,) = (
            metadata
            for metadata in get_args(annotations[configuration_field.name])[1:]
            if isinstance(metadata, _Specification)
        )
        specifications.append((configuration_field.name, specification))
    return tuple(specifications)


def diagnose_configuration[C: DataclassInstance](
    rule_type: _RuleType[C],
    config: Mapping[object, object],
    config_path: str,
    text_values: list[tuple[str, object]],
) -> list[_Diagnostic]:
    diagnostics: list[_Diagnostic] = []
    names = {name for name, _ in rule_type.specifications}
    for key in sorted(config, key=lambda item: str(item)):
        if isinstance(key, str) and key not in names:
            rejection = rule_type.unknown_field
            diagnostics.append(
                _Diagnostic(rejection.code, f"{config_path}.{key}", rejection.message)
            )
    for name, specification in rule_type.specifications:
        path = f"{config_path}.{name}"
        if name not in config:
            missing = specification.missing
            diagnostics.append(_Diagnostic(missing.code, path, missing.message))
            if isinstance(specification, _NameList) and not specification.checked_when_missing:
                continue
        diagnostics.extend(_diagnose_value(specification, config.get(name), path, text_values))
    return diagnostics


def build_configuration[C: DataclassInstance](
    rule_type: _RuleType[C],
    config: Mapping[object, object],
) -> C:
    values = {
        name: _build_value(specification, config[name])
        for name, specification in rule_type.specifications
    }
    return rule_type.configuration(**values)


def _diagnose_value(
    specification: _Specification,
    value: object,
    path: str,
    text_values: list[tuple[str, object]],
) -> list[_Diagnostic]:
    match specification:
        case _Name(invalid=invalid):
            text_values.append((path, value))
            valid = isinstance(value, str) and value != ""
        case _Choice(invalid=invalid, choices=choices):
            text_values.append((path, value))
            # YAML sequences and mappings are unhashable, so the set lookup needs text first.
            valid = isinstance(value, str) and value in choices
        case _NameList(invalid=invalid):
            if not isinstance(value, list) or not value:
                return [_Diagnostic(invalid.code, path, invalid.message)]
            return _diagnose_names(specification, value, path, text_values)
        case _PositiveFiniteNumber(invalid=invalid):
            valid = (
                not isinstance(value, bool)
                and isinstance(value, int | float)
                and isfinite(value)
                and value > 0
            )
    return [] if valid else [_Diagnostic(invalid.code, path, invalid.message)]


def _diagnose_names(
    specification: _NameList,
    values: list[object],
    path: str,
    text_values: list[tuple[str, object]],
) -> list[_Diagnostic]:
    diagnostics: list[_Diagnostic] = []
    seen: set[str] = set()
    for index, value in enumerate(values):
        value_path = f"{path}[{index}]"
        text_values.append((value_path, value))
        if not isinstance(value, str) or value == "":
            rejection = specification.invalid_item
        elif value in seen:
            rejection = specification.duplicate_item
        else:
            seen.add(value)
            continue
        diagnostics.append(_Diagnostic(rejection.code, value_path, rejection.message))
    return diagnostics


def _build_value(specification: _Specification, value: object) -> object:
    match specification:
        case _Name() | _Choice():
            return cast(str, value)
        case _NameList():
            return tuple(cast(list[str], value))
        case _PositiveFiniteNumber():
            return float(cast(int | float, value))
