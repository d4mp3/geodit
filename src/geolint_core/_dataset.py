from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from math import isnan
from types import MappingProxyType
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


class _DatasetArtifactReadingError(Exception):
    """Dataset Artifact content that cannot be read.

    Adapters raise it instead of any reading-library exception, so a library's error types
    never become domain errors. `message` is the display-safe text of the Technical Failure
    the core states for it; without one, the core states that the Dataset Artifact could
    not be read completely.
    """

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message)
        self._message = message

    @property
    def message(self) -> str | None:
        return self._message


@dataclass(frozen=True)
class _UnreadableValue:
    """A value its adapter could not canonicalise, whether mistyped or unconvertible.

    Reading it raises a reading error, so only a Rule that reads the value fails, exactly
    when it reads it.
    """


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
            raise _DatasetArtifactReadingError(
                "Delivery Package field value has an invalid source representation."
            )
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


def geometry_state(geometry: BaseGeometry | None) -> _GeometryState:
    """The state every adapter and the builder record for one decoded geometry."""

    if geometry is None:
        return _GeometryState(
            geometry_type=None,
            is_null=True,
            is_empty=None,
            is_valid=None,
            has_z=None,
            has_m=None,
        )
    return _GeometryState(
        geometry_type=geometry.geom_type,
        is_null=False,
        is_empty=bool(geometry.is_empty),
        is_valid=bool(geometry.is_valid),
        has_z=bool(geometry.has_z),
        has_m=bool(geometry.has_m),
    )


# The builder below makes Datasets from plain Python values without reading a Dataset
# Artifact, so Rule evaluation can be exercised without GDAL.

# A built Dataset has no Dataset Artifact bytes to hash. Tests that compare it with a
# real read pass that read's format and hash instead of this placeholder.
_UNIDENTIFIED_CONTENT_SHA256 = "sha256:" + "0" * 64


def build_dataset(
    *layers: _Layer,
    format: str = "in_memory",
    content_sha256: str = _UNIDENTIFIED_CONTENT_SHA256,
) -> _Dataset:
    _reject_ambiguous_names("Layer", [layer.name for layer in layers])
    return _Dataset(format=format, content_sha256=content_sha256, layers=layers)


def build_layer(
    name: str,
    *,
    fields: Iterable[_Field] = (),
    geometry: _GeometryColumn | None = None,
    feature_count: int | None = None,
) -> _Layer:
    fields = tuple(fields)
    if not name:
        raise ValueError("a Layer needs a name")
    _reject_ambiguous_names("field", [field.name for field in fields])
    if feature_count is None:
        feature_count = _feature_count_of(fields, geometry)
    if feature_count < 0:
        raise ValueError(f"feature count {feature_count} of Layer {name!r} is negative")
    if geometry is not None and len(geometry.states) != feature_count:
        raise ValueError(f"geometries of Layer {name!r} must cover every feature")
    for field in fields:
        if len(field.nulls) != feature_count:
            raise ValueError(f"values of field {field.name!r} must cover every feature")
    return _Layer(
        name=name,
        fields=MappingProxyType({field.name: field for field in fields}),
        feature_count=feature_count,
        geometry=geometry,
    )


def _feature_count_of(fields: tuple[_Field, ...], geometry: _GeometryColumn | None) -> int:
    if fields:
        return len(fields[0].nulls)
    return 0 if geometry is None else len(geometry.states)


def _reject_ambiguous_names(kind: str, names: Sequence[str]) -> None:
    # Adapters reject names that differ only in case, as SQLite table names do.
    if len({name.casefold() for name in names}) != len(names):
        raise ValueError(f"{kind} names {list(names)!r} are ambiguous")


_CANONICAL_VALUE_TYPES: Mapping[_LogicalType, type] = {
    _LogicalType.BOOLEAN: bool,
    _LogicalType.INTEGER: int,
    _LogicalType.REAL: float,
    _LogicalType.STRING: str,
    _LogicalType.JSON: str,
    _LogicalType.UUID: str,
    _LogicalType.DATE: str,
    _LogicalType.TIME: str,
    _LogicalType.DATETIME: str,
    _LogicalType.BINARY: bytes,
}


def build_field(
    name: str,
    logical_type: _LogicalType | None,
    values: Sequence[_FieldValue | _UnreadableValue | None],
    *,
    source_type: _SourceType | None = None,
) -> _Field:
    """A field whose None values are its nulls."""

    import numpy as np

    if logical_type is not None:
        for value in values:
            if not _is_canonical(value, logical_type):
                raise ValueError(f"{value!r} is not a canonical {logical_type} value")
    nulls = np.fromiter((value is None for value in values), dtype=np.bool_, count=len(values))
    nulls.setflags(write=False)
    canonical_values = None
    if logical_type is not None:
        canonical_values = np.empty(len(values), dtype=object)
        canonical_values[:] = list(values)
        canonical_values.setflags(write=False)
    return _Field(
        name=name,
        logical_type=logical_type,
        source_type=(
            _SourceType("in_memory", str(logical_type or "untyped"))
            if source_type is None
            else source_type
        ),
        nulls=nulls,
        values=canonical_values,
    )


def _is_canonical(value: object, logical_type: _LogicalType) -> bool:
    if value is None or isinstance(value, _UnreadableValue):
        return True
    if isinstance(value, float) and isnan(value):
        # Every adapter reads a stored NaN real as a null.
        return False
    # bool subclasses int, but no adapter yields a boolean for an integer field.
    return isinstance(value, _CANONICAL_VALUE_TYPES[logical_type]) and (
        logical_type is _LogicalType.BOOLEAN or not isinstance(value, bool)
    )


def build_geometry_column(
    geometries: Sequence[BaseGeometry | None],
    *,
    crs: str | None,
    crs_status: _CrsStatus | None = None,
) -> _GeometryColumn:
    """A geometry column; its CRS status follows from its CRS unless one is given."""

    import numpy as np
    from shapely.geometry.base import BaseGeometry

    if crs_status is None:
        crs_status = _CrsStatus.MISSING if crs is None else _CrsStatus.USABLE
    # Adapters report a CRS as missing only when the source declares none, and as usable
    # only when they resolved one; an unusable CRS may or may not have been read.
    if (crs_status is _CrsStatus.MISSING and crs is not None) or (
        crs_status is _CrsStatus.USABLE and crs is None
    ):
        raise ValueError(f"CRS status {crs_status} contradicts CRS {crs!r}")
    for geometry in geometries:
        if geometry is not None and not isinstance(geometry, BaseGeometry):
            raise ValueError(f"{geometry!r} is not a decoded geometry")
    column = np.empty(len(geometries), dtype=object)
    column[:] = list(geometries)
    column.setflags(write=False)
    return _GeometryColumn(
        crs=crs,
        crs_status=crs_status,
        geometries=column,
        states=tuple(geometry_state(geometry) for geometry in geometries),
    )
