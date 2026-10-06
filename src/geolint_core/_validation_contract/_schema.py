"""The declared contract schema and the walk that checks and builds a Validation Contract."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from math import isfinite
from re import fullmatch
from typing import Any, Final, cast

from geolint_core._contract_validation_failure import _Diagnostic, _MappingKey, _SourcePath
from geolint_core._rule_types import REGISTRY
from geolint_core._rule_types._rule_type import _DeclaredRule, _RuleHeader
from geolint_core._severity import Severity
from geolint_core._validation_contract._boundary import _Boundary, parse_boundary
from geolint_core._validation_contract._specification import (
    _BoundaryDefinition,
    _Choice,
    _Constant,
    _Identifier,
    _Mapping,
    _NameList,
    _Pattern,
    _PositiveFiniteNumber,
    _Rejection,
    _RuleConfiguration,
    _Sequence,
    _Specification,
    _Text,
)

_RULE_MISSING = _Rejection("missing_required_field", "Rule is missing a required field.")
_ROOT_MISSING = _Rejection(
    "missing_required_field", "Validation Contract is missing a required field."
)

RULE_SCHEMA: Final = _Mapping(
    invalid=_Rejection("invalid_rule", "Each Rule declaration must be a mapping."),
    unknown_field=_Rejection("unknown_field", "Rule contains an unknown field."),
    fields=(
        (
            "rule_id",
            _Identifier(
                missing=_RULE_MISSING,
                invalid=_Rejection("invalid_rule_id", "Rule rule_id must be lower_snake_case."),
                pattern=r"[a-z][a-z0-9_]*",
                duplicate=_Rejection("duplicate_rule_id", "Rule identifiers must be unique."),
            ),
        ),
        (
            "type",
            _Choice(
                missing=_RULE_MISSING,
                invalid=_Rejection(
                    "unknown_rule_type",
                    "Rule type must be one of the sealed Phase 01 built-in types.",
                ),
                choices=frozenset(REGISTRY),
            ),
        ),
        (
            "severity",
            _Choice(
                missing=_RULE_MISSING,
                invalid=_Rejection(
                    "invalid_rule_severity",
                    "Rule severity must be info, warning, error, or critical.",
                ),
                choices=frozenset(severity.value for severity in Severity),
            ),
        ),
        (
            "suggested_action",
            _Text(
                missing=_RULE_MISSING,
                invalid=_Rejection(
                    "invalid_suggested_action", "Rule suggested_action must be non-empty text."
                ),
            ),
        ),
        (
            "config",
            _RuleConfiguration(
                missing=_RULE_MISSING,
                invalid=_Rejection("invalid_rule_config", "Rule config must be a mapping."),
                selected_by="type",
            ),
        ),
    ),
)

CONTRACT_SCHEMA: Final = _Mapping(
    invalid=_Rejection("invalid_document", "Validation Contract must be a mapping."),
    unknown_field=_Rejection("unknown_field", "Validation Contract contains an unknown field."),
    fields=(
        (
            "schema_version",
            _Constant(
                missing=_ROOT_MISSING,
                invalid=_Rejection(
                    "unsupported_schema_version",
                    "Validation Contract schema_version must be integer 1.",
                ),
                value=1,
            ),
        ),
        (
            "contract_id",
            _Identifier(
                missing=_ROOT_MISSING,
                invalid=_Rejection(
                    "invalid_contract_id",
                    "Validation Contract contract_id must be a lowercase slug.",
                ),
                pattern=r"[a-z][a-z0-9-]*",
            ),
        ),
        (
            "contract_version",
            _Pattern(
                missing=_ROOT_MISSING,
                invalid=_Rejection(
                    "invalid_contract_version",
                    "Validation Contract contract_version must be SemVer major.minor.patch.",
                ),
                pattern=r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)",
            ),
        ),
        (
            "expected_crs",
            _Pattern(
                missing=_ROOT_MISSING,
                invalid=_Rejection(
                    "invalid_expected_crs",
                    "Validation Contract expected_crs must be canonical EPSG:<positive-integer>.",
                ),
                pattern=r"EPSG:[1-9]\d*",
            ),
        ),
        (
            "boundary",
            _BoundaryDefinition(
                invalid=_Rejection("invalid_boundary", "Boundary must be a mapping."),
                not_exactly_one=_Rejection(
                    "invalid_boundary",
                    "Boundary must contain exactly one bbox or wkt definition.",
                ),
                invalid_bbox=_Rejection(
                    "invalid_boundary",
                    "Boundary bbox must contain ordered finite minx, miny, maxx, maxy values.",
                ),
                wkt_not_text=_Rejection("invalid_boundary", "Boundary WKT must be text."),
                malformed_wkt=_Rejection(
                    "invalid_boundary", "Boundary WKT must be a valid Polygon or MultiPolygon."
                ),
                wkt_not_polygonal=_Rejection(
                    "invalid_boundary", "Boundary WKT must be a Polygon or MultiPolygon."
                ),
                wkt_too_large=_Rejection(
                    "boundary_too_large", "Boundary WKT exceeds the coordinate-position limit."
                ),
                invalid_wkt_geometry=_Rejection(
                    "invalid_boundary",
                    "Boundary WKT must be a valid two-dimensional Polygon or MultiPolygon.",
                ),
                wkt_coordinate_limit=10_000,
            ),
        ),
        (
            "rules",
            _Sequence(
                missing=_ROOT_MISSING,
                invalid=_Rejection(
                    "missing_rules",
                    "Validation Contract rules must be a non-empty ordered sequence.",
                ),
                too_long=_Rejection(
                    "too_many_rules", "Validation Contract declares more than 256 Rules."
                ),
                max_length=256,
                item=RULE_SCHEMA,
            ),
        ),
    ),
)


@dataclass(frozen=True)
class _ByteLimit:
    max_bytes: int
    exceeded: _Rejection
    # Identifiers have always been measured by their ASCII bytes alone.
    ascii_only: bool = False

    def is_exceeded_by(self, value: str) -> bool:
        encoded = (
            value.encode("ascii", errors="ignore") if self.ascii_only else value.encode("utf-8")
        )
        return len(encoded) > self.max_bytes


# Explicit defensive limits guarding against memory exhaustion and ReDoS from untrusted
# contracts. The walk applies them to every text value, so Rule Type specifications never
# see them.
TEXT_LIMIT: Final = _ByteLimit(
    4_096, _Rejection("text_too_large", "Validation Contract text exceeds the byte limit.")
)
IDENTIFIER_LIMIT: Final = _ByteLimit(
    128,
    _Rejection("identifier_too_large", "Validation Contract identifier exceeds the byte limit."),
    ascii_only=True,
)


# Stands for every key the schema does not declare where it appears, so no user-supplied
# key reaches a diagnostic path.
UNDECLARED_FIELD: Final = "<field>"


def display_path(path: _SourcePath, text_at: Callable[[_SourcePath], str | None]) -> str:
    """Name a source path with schema-declared names and indexes alone.

    `text_at` reads the source's text scalars, so a Rule's configuration is named after
    the Rule Type its sibling `type` selects.
    """

    shown = "$"
    schema: object = CONTRACT_SCHEMA
    for position, segment in enumerate(path):
        if isinstance(segment, int):
            shown += f"[{segment}]"
            schema = schema.item if isinstance(schema, _Sequence) else None
        elif isinstance(segment, _MappingKey):
            shown += f".{segment.value}"
            schema = None
        else:
            schema = _declared_field(schema, segment, path[:position], text_at)
            shown += f".{UNDECLARED_FIELD if schema is None else segment}"
    return shown


# Boundary parts are declared names, but nothing below them is, so any key there is
# shown as the placeholder.
_UNNAMED_PARTS: Final = object()


def _declared_field(
    schema: object,
    name: str,
    mapping_path: _SourcePath,
    text_at: Callable[[_SourcePath], str | None],
) -> object | None:
    match schema:
        case _Mapping(fields=fields):
            return dict(fields).get(name)
        case _RuleConfiguration(selected_by=selected_by):
            rule_type = text_at((*mapping_path[:-1], selected_by))
            if rule_type is not None and rule_type in REGISTRY:
                return dict(REGISTRY[rule_type].specifications).get(name)
        case _BoundaryDefinition(parts=parts) if name in parts:
            return _UNNAMED_PARTS
    return None


@dataclass(frozen=True)
class _ValidationContract:
    schema_version: int
    contract_id: str
    contract_version: str
    expected_crs: str
    boundary: _Boundary | None
    rules: tuple[_DeclaredRule[Any], ...]


def read_contract(document: object) -> tuple[_ValidationContract | None, list[_Diagnostic]]:
    walk = _SchemaWalk()
    values = walk.mapping(CONTRACT_SCHEMA, document, "$")
    if walk.diagnostics:
        return None, walk.diagnostics
    return _build_contract(cast(dict[str, Any], values)), []


class _Invalid:
    pass


_INVALID: Final = _Invalid()


class _SchemaWalk:
    """Collects every diagnostic of one document and returns built values or _INVALID."""

    def __init__(self) -> None:
        self.diagnostics: list[_Diagnostic] = []
        self._seen: dict[_Identifier, set[str]] = {}

    def mapping(self, schema: _Mapping, value: object, path: str) -> object:
        if not isinstance(value, dict):
            return self._reject(schema.invalid, path)
        mapping = cast(dict[object, object], value)
        reported = len(self.diagnostics)
        names = {name for name, _ in schema.fields}
        # Keys past the YAML depth limit are left unconstructed, which the gate reports.
        for key in mapping:
            if isinstance(key, str) and key not in names:
                self._reject(schema.unknown_field, f"{path}.{UNDECLARED_FIELD}")
        values: dict[str, object] = {}
        for name, specification in schema.fields:
            field_path = f"{path}.{name}"
            if name not in mapping:
                if specification.missing is None:
                    continue
                self._reject(specification.missing, field_path)
                if isinstance(specification, _NameList) and not specification.checked_when_missing:
                    continue
            values[name] = self._value(specification, mapping.get(name), field_path, mapping)
        return values if len(self.diagnostics) == reported else _INVALID

    def _value(
        self,
        specification: _Specification,
        value: object,
        path: str,
        siblings: Mapping[object, object],
    ) -> object:
        match specification:
            case _Identifier():
                self._limit(IDENTIFIER_LIMIT, value, path)
                return self._identifier(specification, value, path)
            case _Pattern(invalid=invalid, pattern=pattern):
                self._limit(TEXT_LIMIT, value, path)
                valid = isinstance(value, str) and fullmatch(pattern, value) is not None
            case _Text(invalid=invalid):
                self._limit(TEXT_LIMIT, value, path)
                valid = isinstance(value, str) and value != ""
            case _Choice(invalid=invalid, choices=choices):
                self._limit(TEXT_LIMIT, value, path)
                # YAML sequences and mappings are unhashable, so the set lookup needs text first.
                valid = isinstance(value, str) and value in choices
            case _NameList(invalid=invalid):
                if not isinstance(value, list) or not value:
                    return self._reject(invalid, path)
                return self._names(specification, value, path)
            case _PositiveFiniteNumber(invalid=invalid):
                valid = (
                    not isinstance(value, bool)
                    and isinstance(value, int | float)
                    and isfinite(value)
                    and value > 0
                )
                if valid:
                    return float(cast(int | float, value))
            case _Constant(invalid=invalid, value=constant):
                valid = value == constant
            case _BoundaryDefinition():
                boundary = parse_boundary(specification, value, path)
                if isinstance(boundary, _Boundary):
                    return boundary
                return self._reject(*boundary)
            case _RuleConfiguration(invalid=invalid, selected_by=selected_by):
                if not isinstance(value, dict):
                    return self._reject(invalid, path)
                rule_type = siblings.get(selected_by)
                if not isinstance(rule_type, str) or rule_type not in REGISTRY:
                    return _INVALID
                registered = REGISTRY[rule_type]
                schema = _Mapping(invalid, registered.unknown_field, registered.specifications)
                return self.mapping(schema, value, path)
            case _Sequence():
                return self._sequence(specification, value, path)
        return value if valid else self._reject(invalid, path)

    def _identifier(self, specification: _Identifier, value: object, path: str) -> object:
        if not isinstance(value, str) or fullmatch(specification.pattern, value) is None:
            return self._reject(specification.invalid, path)
        if specification.duplicate is not None:
            seen = self._seen.setdefault(specification, set())
            if value in seen:
                return self._reject(specification.duplicate, path)
            seen.add(value)
        return value

    def _names(self, specification: _NameList, values: list[object], path: str) -> object:
        reported = len(self.diagnostics)
        seen: set[str] = set()
        for index, value in enumerate(values):
            value_path = f"{path}[{index}]"
            self._limit(TEXT_LIMIT, value, value_path)
            if not isinstance(value, str) or value == "":
                self._reject(specification.invalid_item, value_path)
            elif value in seen:
                self._reject(specification.duplicate_item, value_path)
            else:
                seen.add(value)
        return tuple(cast(list[str], values)) if len(self.diagnostics) == reported else _INVALID

    def _sequence(self, specification: _Sequence, value: object, path: str) -> object:
        if not isinstance(value, list) or not value:
            return self._reject(specification.invalid, path)
        reported = len(self.diagnostics)
        if len(value) > specification.max_length:
            self._reject(specification.too_long, path)
        items = [
            self.mapping(specification.item, item, f"{path}[{index}]")
            for index, item in enumerate(value)
        ]
        return items if len(self.diagnostics) == reported else _INVALID

    def _limit(self, limit: _ByteLimit, value: object, path: str) -> None:
        if isinstance(value, str) and limit.is_exceeded_by(value):
            self._reject(limit.exceeded, path)

    def _reject(self, rejection: _Rejection, path: str) -> _Invalid:
        self.diagnostics.append(_Diagnostic(rejection.code, path, rejection.message))
        return _INVALID


def _build_contract(values: dict[str, Any]) -> _ValidationContract:
    rules: list[_DeclaredRule[Any]] = []
    for rule in values["rules"]:
        registered = REGISTRY[rule["type"]]
        header = _RuleHeader(
            rule_id=rule["rule_id"],
            severity=Severity(rule["severity"]),
            suggested_action=rule["suggested_action"],
        )
        rules.append(_DeclaredRule(header, registered, registered.configuration(**rule["config"])))
    return _ValidationContract(
        schema_version=values["schema_version"],
        contract_id=values["contract_id"],
        contract_version=values["contract_version"],
        expected_crs=values["expected_crs"],
        boundary=values.get("boundary"),
        rules=tuple(rules),
    )
