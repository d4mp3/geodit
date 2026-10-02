from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, cast

# Rule Type modules import the logical types from here, and loading the Rule Type
# registry stays free of NumPy and Shapely.
if TYPE_CHECKING:
    import numpy as np
    from numpy.typing import NDArray
    from shapely.geometry.base import BaseGeometry


class _CrsStatus(StrEnum):
    MISSING = "missing"
    UNUSABLE = "unusable"
    USABLE = "usable"


class _LogicalType(StrEnum):
    BOOLEAN = "boolean"
    INTEGER = "integer"
    REAL = "real"
    STRING = "string"
    JSON = "json"
    UUID = "uuid"
    DATE = "date"
    TIME = "time"
    DATETIME = "datetime"
    BINARY = "binary"


@dataclass(frozen=True)
class _SourceType:
    """A field type named in its format's own vocabulary, such as an OGR type and subtype."""

    name: str
    subtype: str

    def __str__(self) -> str:
        return f"{self.name}/{self.subtype}"


# Date, time and datetime values are ISO 8601 text, so every adapter renders them alike.
type _FieldValue = bool | int | float | str | bytes


@dataclass(frozen=True)
class _UnreadableValue:
    """A value its adapter could not canonicalise.

    Reading it raises the failure its source representation caused, so only a Rule that
    reads the value fails, exactly when it reads it.
    """

    error: Exception


@dataclass(frozen=True)
class _Field:
    """A field whose adapter canonicalised every value for its logical type.

    A field without a logical type carries only its null mask, because no Rule can
    interpret its values. `values` stays a read-only NumPy array so a Layer at the
    feature budget does not hold one Python object per value.
    """

    name: str
    logical_type: _LogicalType | None
    source_type: _SourceType
    nulls: NDArray[np.bool_]
    values: NDArray[np.generic] | None

    def is_null(self, index: int) -> bool:
        return bool(self.nulls[index])

    def value(self, index: int) -> _FieldValue:
        if self.values is None or self.nulls[index]:
            raise AssertionError(f"field {self.name!r} has no value at feature {index}")
        value = self.values[index]
        if isinstance(value, _UnreadableValue):
            raise value.error
        if self.values.dtype.kind == "M":
            return str(value)
        # Only NumPy scalars have `item`; object-array elements are Python values already.
        return cast(_FieldValue, value.item() if hasattr(value, "item") else value)


@dataclass(frozen=True)
class _GeometryState:
    geometry_type: str | None
    is_null: bool
    is_empty: bool | None
    is_valid: bool | None
    has_z: bool | None
    has_m: bool | None


@dataclass(frozen=True)
class _GeometryColumn:
    """A geometry column whose adapter decoded every feature's geometry exactly once.

    `geometries` holds None for a null geometry, so it lines up with `states`.
    """

    crs: str | None
    crs_status: _CrsStatus
    geometries: NDArray[np.object_]
    states: tuple[_GeometryState, ...]

    def geometry(self, index: int) -> BaseGeometry:
        geometry = self.geometries[index]
        if geometry is None:
            raise AssertionError(f"feature {index} has null geometry")
        return cast("BaseGeometry", geometry)


@dataclass(frozen=True)
class _Layer:
    name: str
    fields: Mapping[str, _Field]
    feature_count: int
    geometry: _GeometryColumn | None

    def __post_init__(self) -> None:
        # Rules iterate features by index and look geometry up by that index, so every
        # adapter must deliver exactly one geometry and one state per feature.
        if self.geometry is not None and not (
            len(self.geometry.states) == len(self.geometry.geometries) == self.feature_count
        ):
            raise AssertionError("geometry states must cover every feature of the Layer")


@dataclass(frozen=True)
class _Dataset:
    format: str
    content_sha256: str
    layers: tuple[_Layer, ...]
