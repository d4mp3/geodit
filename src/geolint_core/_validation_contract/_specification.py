"""The declarative specification vocabulary of the contract schema and Rule Types (ADR 0007).

Specifications carry their codes and messages as data, and the contract schema walk alone
interprets them, so checking a contract field never needs field-specific code.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from typing import TYPE_CHECKING, ClassVar, get_args, get_type_hints

if TYPE_CHECKING:
    from _typeshed import DataclassInstance


@dataclass(frozen=True)
class _Rejection:
    code: str
    message: str


@dataclass(frozen=True)
class _Text:
    """Non-empty text."""

    missing: _Rejection
    invalid: _Rejection
    value_type: ClassVar[object] = str


@dataclass(frozen=True)
class _LayerRole:
    """The name references a Layer of the Dataset."""

    # The names identifying a Rule's target form its repeated selector, so two Rules of
    # one type naming the same target repeat each other.
    target: bool


@dataclass(frozen=True)
class _FieldRole:
    """The name references a field of the Layer that a sibling configuration field names."""

    layer: str
    target: bool


_NameRole = _LayerRole | _FieldRole


@dataclass(frozen=True)
class _Name(_Text):
    role: _NameRole


@dataclass(frozen=True)
class _NameList:
    missing: _Rejection
    invalid: _Rejection
    invalid_item: _Rejection
    duplicate_item: _Rejection
    role: _NameRole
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


@dataclass(frozen=True)
class _Pattern:
    """Text matching a regular expression in full."""

    missing: _Rejection
    invalid: _Rejection
    pattern: str


@dataclass(frozen=True)
class _Identifier(_Pattern):
    """A pattern-matched identifier, bounded by the identifier rather than the text limit."""

    # Set when the identifier must be unique across the Validation Contract.
    duplicate: _Rejection | None = None


@dataclass(frozen=True)
class _Constant:
    missing: _Rejection
    invalid: _Rejection
    value: object


@dataclass(frozen=True)
class _BoundaryDefinition:
    """A mapping holding exactly one bbox or one Polygon or MultiPolygon WKT."""

    # Parsed in one pass by _boundary.parse_boundary, so the checked geometry is the built one.
    invalid: _Rejection
    not_exactly_one: _Rejection
    invalid_bbox: _Rejection
    wkt_not_text: _Rejection
    malformed_wkt: _Rejection
    wkt_not_polygonal: _Rejection
    wkt_too_large: _Rejection
    invalid_wkt_geometry: _Rejection
    wkt_coordinate_limit: int
    # The contract may omit the Boundary; a need reports when a Rule requires it.
    missing: None = None
    parts: ClassVar[frozenset[str]] = frozenset({"bbox", "wkt"})


@dataclass(frozen=True)
class _RuleConfiguration:
    """A mapping checked by the configuration specifications of the selected Rule Type."""

    missing: _Rejection
    invalid: _Rejection
    # The sibling field naming the Rule Type whose configuration this is.
    selected_by: str


@dataclass(frozen=True)
class _Mapping:
    invalid: _Rejection
    unknown_field: _Rejection
    fields: tuple[tuple[str, _Specification], ...]


@dataclass(frozen=True)
class _Sequence:
    """A non-empty, bounded sequence of mappings."""

    missing: _Rejection
    invalid: _Rejection
    too_long: _Rejection
    max_length: int
    item: _Mapping


_ConfigurationSpecification = _Name | _NameList | _Choice | _PositiveFiniteNumber
_Specification = (
    _Text
    | _NameList
    | _Choice
    | _PositiveFiniteNumber
    | _Pattern
    | _Constant
    | _BoundaryDefinition
    | _RuleConfiguration
    | _Sequence
)


def configuration_specifications(
    configuration: type[DataclassInstance],
) -> tuple[tuple[str, _ConfigurationSpecification], ...]:
    annotations = get_type_hints(configuration, include_extras=True)
    specifications: list[tuple[str, _ConfigurationSpecification]] = []
    for configuration_field in fields(configuration):
        (specification,) = (
            metadata
            for metadata in get_args(annotations[configuration_field.name])[1:]
            if isinstance(metadata, _ConfigurationSpecification)
        )
        specifications.append((configuration_field.name, specification))
    return tuple(specifications)
