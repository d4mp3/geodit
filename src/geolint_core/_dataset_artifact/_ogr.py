from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any, cast

import numpy as np
import pyogrio
import pyogrio.raw
from numpy.typing import NDArray
from pyogrio.errors import DataLayerError, DataSourceError
from shapely import from_wkb, get_num_coordinates
from shapely.errors import ShapelyError
from shapely.geometry.base import BaseGeometry

from geolint_core._dataset import (
    _CrsStatus,
    _Field,
    _GeometryColumn,
    _GeometryState,
    _Layer,
    _LogicalType,
    _SourceType,
    _UnreadableValue,
    geometry_state,
)
from geolint_core._metering import _Meter


class _UnreadableOgrContent(Exception):
    """Content the OGR adapter family found unreadable without a reading-library error."""


# A text value its declared encoding cannot decode fails the whole native read, so pyogrio
# raises a plain UnicodeDecodeError for unreadable content.
OGR_READING_ERRORS: tuple[type[Exception], ...] = (
    _UnreadableOgrContent,
    DataLayerError,
    DataSourceError,
    ShapelyError,
    UnicodeDecodeError,
)


@dataclass(frozen=True)
class _GeometryValues:
    wkb: NDArray[np.object_]


_ReadGeometryValues = Callable[[NDArray[np.generic], object], _GeometryValues | None]


def preflight_layer_infos(
    layer_sources: tuple[tuple[Path, str], ...],
    meter: _Meter,
) -> tuple[Mapping[str, object], ...]:
    """Charge every Layer's declared field and feature counts before any Layer is read."""

    layer_infos: list[Mapping[str, object]] = []
    for package_path, layer_name in layer_sources:
        layer_info = cast(
            Mapping[str, object],
            pyogrio.read_info(package_path, layer=layer_name),
        )
        fields = cast(Sequence[object], layer_info["fields"])
        feature_count = layer_info.get("features")
        # pyogrio reads at most the declared count, so the declared count bounds the
        # features materialised; a Layer that cannot declare one cannot be metered.
        if (
            not isinstance(feature_count, int)
            or isinstance(feature_count, bool)
            or feature_count < 0
        ):
            raise _UnreadableOgrContent("Layer feature count is unavailable.")
        meter.charge_layer(fields=len(fields), features=feature_count)
        layer_infos.append(layer_info)
    return tuple(layer_infos)


def read_layer(
    package_path: Path,
    layer_name: str,
    *,
    meter: _Meter,
    read_geometry_values: _ReadGeometryValues,
) -> _Layer:
    metadata_value, fids_value, geometry_value, field_data_value = pyogrio.raw.read(
        package_path,
        layer=layer_name,
        return_fids=True,
    )
    metadata = cast(Mapping[str, object], metadata_value)
    field_names = cast(Sequence[object], metadata["fields"])
    field_types = cast(Sequence[object], metadata["ogr_types"])
    field_subtypes = cast(Sequence[object], metadata["ogr_subtypes"])
    field_data = cast(Sequence[NDArray[np.generic]], field_data_value)
    fids = cast(NDArray[np.generic], fids_value)
    normalized_field_names = [str(field_name).casefold() for field_name in field_names]
    if len(normalized_field_names) != len(set(normalized_field_names)):
        raise _UnreadableOgrContent("Layer field names are ambiguous.")
    fields: list[_Field] = []
    for field_name, field_type, field_subtype, values in zip(
        field_names,
        field_types,
        field_subtypes,
        field_data,
        strict=True,
    ):
        meter.charge_work()
        fields.append(
            _canonical_field(
                str(field_name),
                _SourceType(str(field_type), str(field_subtype)),
                values,
                meter,
            )
        )

    return _Layer(
        name=layer_name,
        fields=MappingProxyType({field.name: field for field in fields}),
        feature_count=len(fids),
        geometry=_geometry_column(
            metadata,
            read_geometry_values(fids, geometry_value),
            meter,
        ),
    )


# Result schema version 1 certifies this mapping through field_types; an OGR type and
# subtype pair missing here has no logical type.
_LOGICAL_TYPES = {
    ("OFTInteger", "OFSTBoolean"): _LogicalType.BOOLEAN,
    ("OFTInteger", "OFSTNone"): _LogicalType.INTEGER,
    ("OFTInteger", "OFSTInt16"): _LogicalType.INTEGER,
    ("OFTInteger64", "OFSTNone"): _LogicalType.INTEGER,
    ("OFTReal", "OFSTNone"): _LogicalType.REAL,
    ("OFTReal", "OFSTFloat32"): _LogicalType.REAL,
    ("OFTString", "OFSTNone"): _LogicalType.STRING,
    ("OFTWideString", "OFSTNone"): _LogicalType.STRING,
    ("OFTString", "OFSTJSON"): _LogicalType.JSON,
    ("OFTString", "OFSTUUID"): _LogicalType.UUID,
    ("OFTDate", "OFSTNone"): _LogicalType.DATE,
    ("OFTTime", "OFSTNone"): _LogicalType.TIME,
    ("OFTDateTime", "OFSTNone"): _LogicalType.DATETIME,
    ("OFTBinary", "OFSTNone"): _LogicalType.BINARY,
}


_VARIABLE_WIDTH_TYPES = frozenset(
    {_LogicalType.STRING, _LogicalType.JSON, _LogicalType.UUID, _LogicalType.BINARY}
)


def _canonical_field(
    name: str,
    source_type: _SourceType,
    values: NDArray[np.generic],
    meter: _Meter,
) -> _Field:
    logical_type = _LOGICAL_TYPES.get((source_type.name, source_type.subtype))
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
        name=name,
        logical_type=logical_type,
        source_type=source_type,
        nulls=nulls,
        values=canonical_values,
    )


def _null_mask(values: NDArray[np.generic]) -> NDArray[np.bool_]:
    # pyogrio signals a null as None, NaT, or NaN in an integer or boolean column it
    # widened to float64 to hold the null; a stored NaN real is a null too.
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
            raise _UnreadableOgrContent("Variable-width field value has an invalid representation.")
    return nulls


def _converted(
    values: NDArray[np.generic],
    nulls: NDArray[np.bool_],
    # pyogrio leaves object-array elements untyped, so each converter takes whatever
    # scalar the column holds.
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


def _geometry_column(
    metadata: Mapping[str, object],
    geometry_value: _GeometryValues | None,
    meter: _Meter,
) -> _GeometryColumn | None:
    if geometry_value is None:
        return None

    geometries = np.empty(len(geometry_value.wkb), dtype=object)
    states: list[_GeometryState] = []
    for index, wkb in enumerate(geometry_value.wkb):
        geometries[index], state = _decoded_geometry(wkb, meter)
        states.append(state)
    # A read-only array keeps the Dataset immutable while Rules share its geometries.
    geometries.setflags(write=False)
    crs_value = metadata.get("crs")
    return _GeometryColumn(
        crs=None if crs_value is None else str(crs_value),
        crs_status=_CrsStatus.MISSING if crs_value is None else _CrsStatus.USABLE,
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

    geometry = cast(BaseGeometry, from_wkb(wkb))
    meter.charge_feature_coordinates(int(get_num_coordinates(geometry)))
    return geometry, geometry_state(geometry)
