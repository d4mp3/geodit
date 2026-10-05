"""Turns what any adapter supplies into the Dataset model, whatever the format."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, cast

import numpy as np
from numpy.typing import NDArray
from shapely import from_wkb, get_num_coordinates
from shapely.errors import ShapelyError
from shapely.geometry.base import BaseGeometry

from geolint_core._dataset import (
    _CrsStatus,
    _DatasetArtifactReadingError,
    _Field,
    _GeometryColumn,
    _GeometryState,
    _LogicalType,
    _UnreadableValue,
    geometry_state,
)
from geolint_core._dataset_artifact._adapter import (
    _CrsDeclaration,
    _CrsEvidence,
    _RawColumn,
    _RawGeometry,
)
from geolint_core._metering import _Meter

_VARIABLE_WIDTH_TYPES = frozenset(
    {_LogicalType.STRING, _LogicalType.JSON, _LogicalType.UUID, _LogicalType.BINARY}
)


def canonical_field(column: _RawColumn, feature_count: int, meter: _Meter) -> _Field:
    values = column.values
    if len(values) != feature_count:
        raise AssertionError(f"values of field {column.name!r} must cover every feature")
    logical_type = column.logical_type
    canonical_values: NDArray[np.generic] | None
    if logical_type in _VARIABLE_WIDTH_TYPES:
        object_values = cast(
            NDArray[np.object_],
            values if values.dtype == np.object_ else values.astype(np.object_),
        )
        nulls = _canonicalise_variable_width_values(
            object_values, binary=logical_type is _LogicalType.BINARY, meter=meter
        )
        canonical_values = object_values
    else:
        nulls = _null_mask(values)
        canonical_values = (
            None if logical_type is None else _canonical_values(logical_type, values, nulls)
        )
    # Read-only buffers keep the Dataset immutable while Rules share it.
    nulls.setflags(write=False)
    if canonical_values is not None:
        canonical_values.setflags(write=False)
    return _Field(
        name=column.name,
        logical_type=logical_type,
        source_type=column.source_type,
        nulls=nulls,
        values=canonical_values,
    )


def _null_mask(values: NDArray[np.generic]) -> NDArray[np.bool_]:
    # NaN marks the nulls of an integer or boolean column widened to float64 to hold
    # them, so a stored NaN real is a null too.
    match values.dtype.kind:
        case "f":
            return np.isnan(values)
        case "M":
            return np.isnat(values)
        case "O":
            return np.fromiter(
                (_is_null(value) for value in values), dtype=np.bool_, count=len(values)
            )
        case _:
            return np.zeros(len(values), dtype=np.bool_)


def _is_null(value: object) -> bool:
    if value is None:
        return True
    if isinstance(value, np.datetime64):
        return bool(np.isnat(value))
    if isinstance(value, np.floating):
        return bool(np.isnan(value))
    return False


def _canonical_values(
    logical_type: _LogicalType,
    values: NDArray[np.generic],
    nulls: NDArray[np.bool_],
) -> NDArray[np.generic]:
    kind = values.dtype.kind
    match logical_type:
        case _LogicalType.BOOLEAN if kind in "biuf":
            return values.astype(np.bool_)
        case _LogicalType.BOOLEAN:
            return _converted(values, nulls, bool)
        case _LogicalType.INTEGER if kind in "iu":
            return values
        case _LogicalType.INTEGER if kind == "f":
            filled = np.where(nulls, 0.0, values)
            # A widened int64 near its limit can round to 2**63, which only a Python
            # integer holds.
            if np.all(np.abs(filled) < 2.0**63):
                return filled.astype(np.int64)
            return _converted(values, nulls, int)
        case _LogicalType.INTEGER:
            return _converted(values, nulls, int)
        case _LogicalType.REAL if kind == "f":
            return values
        case _LogicalType.REAL:
            return _converted(values, nulls, float)
        case _LogicalType.STRING | _LogicalType.JSON | _LogicalType.UUID | _LogicalType.BINARY:
            raise AssertionError("variable-width values are canonicalised with the budget")
        case _LogicalType.DATE | _LogicalType.DATETIME if kind == "M":
            # The Dataset renders datetime64 as ISO 8601 text on access, which keeps
            # eight bytes per value instead of one string object.
            return values
        case _LogicalType.DATE | _LogicalType.DATETIME:
            return _converted(values, nulls, str)
        case _LogicalType.TIME:
            return _converted(values, nulls, _time_text)


def _canonicalise_variable_width_values(
    values: NDArray[np.object_],
    *,
    binary: bool,
    meter: _Meter,
) -> NDArray[np.bool_]:
    # The budget is spent value by value as each value is canonicalised, so an oversized
    # value fails the read before any later value is inspected.
    nulls = np.zeros(len(values), dtype=np.bool_)
    for index, value in enumerate(values):
        if value is None:
            nulls[index] = True
        elif isinstance(value, str):
            meter.charge_variable_width_value(len(value.encode("utf-8")))
            if binary:
                values[index] = _UnreadableValue()
        elif isinstance(value, bytes | bytearray | memoryview):
            meter.charge_variable_width_value(len(value))
            values[index] = bytes(value) if binary else _UnreadableValue()
        else:
            raise _DatasetArtifactReadingError()
    return nulls


def _converted(
    values: NDArray[np.generic],
    nulls: NDArray[np.bool_],
    # Object-array elements are untyped, so each converter takes whatever scalar the
    # column holds.
    convert: Callable[[Any], object],
) -> NDArray[np.object_]:
    return np.fromiter(
        (
            None if is_null else _converted_value(value, convert)
            for value, is_null in zip(values, nulls, strict=True)
        ),
        dtype=object,
        count=len(values),
    )


def _converted_value(value: object, convert: Callable[[Any], object]) -> object:
    # A value that cannot be converted fails only the Rule that reads it, never the read.
    # Only conversion errors mark it unreadable; exhausted resources stay engine failures.
    try:
        return convert(value)
    except OverflowError, TypeError, ValueError:
        return _UnreadableValue()


def _time_text(value: object) -> object:
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def decoded_geometry_column(
    raw_geometry: _RawGeometry | None, meter: _Meter
) -> _GeometryColumn | None:
    if raw_geometry is None:
        return None

    geometries = np.empty(len(raw_geometry.wkb), dtype=object)
    states: list[_GeometryState] = []
    for index, wkb in enumerate(raw_geometry.wkb):
        geometries[index], state = _decoded_geometry(wkb, meter)
        states.append(state)
    # A read-only array keeps the Dataset immutable while Rules share its geometries.
    geometries.setflags(write=False)
    return _GeometryColumn(
        crs=raw_geometry.crs.crs,
        crs_status=_crs_status(raw_geometry.crs),
        geometries=geometries,
        states=tuple(states),
    )


def _decoded_geometry(
    wkb: object,
    meter: _Meter,
) -> tuple[BaseGeometry | None, _GeometryState]:
    if wkb is None:
        meter.charge_work()
        return None, geometry_state(None)

    try:
        geometry = cast(BaseGeometry, from_wkb(wkb))
    except ShapelyError as error:
        raise _DatasetArtifactReadingError() from error
    meter.charge_feature_coordinates(int(get_num_coordinates(geometry)))
    return geometry, geometry_state(geometry)


def _crs_status(evidence: _CrsEvidence) -> _CrsStatus:
    if evidence.declaration is _CrsDeclaration.UNUSABLE:
        return _CrsStatus.UNUSABLE
    if evidence.crs is None:
        # A declared CRS the reading library could not resolve is unusable, not missing.
        if evidence.declaration is _CrsDeclaration.DECLARED:
            return _CrsStatus.UNUSABLE
        return _CrsStatus.MISSING
    return _CrsStatus.USABLE
