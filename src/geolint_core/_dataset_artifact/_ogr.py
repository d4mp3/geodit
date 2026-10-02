from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import numpy as np
import pyogrio
import pyogrio.raw
from numpy.typing import NDArray
from pyogrio.errors import DataLayerError
from shapely import from_wkb, get_num_coordinates
from shapely.geometry.base import BaseGeometry

from geolint_core import ResourceBudget, TechnicalFailure
from geolint_core._dataset import (
    _CrsStatus,
    _Field,
    _GeometryColumn,
    _GeometryState,
    _Layer,
    _LogicalType,
    _SourceType,
    _UnreadableValue,
)
from geolint_core._dataset_artifact._workload import _WorkloadConsumption, enforce_limit
from geolint_core._execution import _ExecutionGuard


@dataclass(frozen=True)
class _GeometryValues:
    wkb: NDArray[np.object_]
    srs_ids: tuple[int | None, ...]


_ReadGeometryValues = Callable[[NDArray[np.generic], object], _GeometryValues | None]


def preflight_layer_infos(
    layer_sources: tuple[tuple[Path, str], ...],
    resource_budget: ResourceBudget,
    guard: _ExecutionGuard | None = None,
) -> tuple[Mapping[str, object], ...]:
    layer_infos: list[Mapping[str, object]] = []
    total_features = 0
    for package_path, layer_name in layer_sources:
        if guard is not None:
            guard.check()
        layer_info = cast(
            Mapping[str, object],
            pyogrio.read_info(package_path, layer=layer_name),
        )
        if guard is not None:
            guard.check()
        fields = cast(Sequence[object], layer_info["fields"])
        feature_count = layer_info.get("features")
        enforce_limit(
            len(fields),
            resource_budget.max_fields_per_layer,
            "fields per layer",
        )
        if isinstance(feature_count, int) and not isinstance(feature_count, bool):
            enforce_limit(
                feature_count,
                resource_budget.max_features_per_layer,
                "features per layer",
            )
            total_features += feature_count
            enforce_limit(
                total_features,
                resource_budget.max_total_features,
                "total features",
            )
        layer_infos.append(layer_info)
    return tuple(layer_infos)


def read_layer(
    package_path: Path,
    layer_name: str,
    *,
    consumption: _WorkloadConsumption,
    read_geometry_values: _ReadGeometryValues,
) -> _Layer:
    metadata_value, fids_value, geometry_value, field_data_value = pyogrio.raw.read(
        package_path,
        layer=layer_name,
        return_fids=True,
    )
    if consumption.guard is not None:
        consumption.guard.check()
    metadata = cast(Mapping[str, object], metadata_value)
    field_names = cast(Sequence[object], metadata["fields"])
    field_types = cast(Sequence[object], metadata["ogr_types"])
    field_subtypes = cast(Sequence[object], metadata["ogr_subtypes"])
    field_data = cast(Sequence[NDArray[np.generic]], field_data_value)
    fids = cast(NDArray[np.generic], fids_value)
    consumption.consume_layer(field_count=len(field_names), feature_count=len(fids))
    normalized_field_names = [str(field_name).casefold() for field_name in field_names]
    if len(normalized_field_names) != len(set(normalized_field_names)):
        raise DataLayerError("Layer field names are ambiguous.")
    fields: list[_Field] = []
    for field_name, field_type, field_subtype, values in zip(
        field_names,
        field_types,
        field_subtypes,
        field_data,
        strict=True,
    ):
        if consumption.guard is not None:
            consumption.guard.check()
        fields.append(
            _canonical_field(
                str(field_name),
                _SourceType(str(field_type), str(field_subtype)),
                values,
                consumption,
            )
        )

    return _Layer(
        name=layer_name,
        fields=tuple(fields),
        feature_count=len(fids),
        geometry=_geometry_column(
            metadata,
            read_geometry_values(fids, geometry_value),
            consumption,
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
    consumption: _WorkloadConsumption,
) -> _Field:
    logical_type = _LOGICAL_TYPES.get((source_type.name, source_type.subtype))
    canonical_values: NDArray[np.generic] | None
    if logical_type in _VARIABLE_WIDTH_TYPES:
        object_values = cast(
            NDArray[np.object_],
            values if values.dtype == np.object_ else values.astype(np.object_),
        )
        nulls = _canonicalise_variable_width_values(
            object_values, binary=logical_type is _LogicalType.BINARY, consumption=consumption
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
    consumption: _WorkloadConsumption,
) -> NDArray[np.bool_]:
    # The budget is spent value by value as each value is canonicalised, so an oversized
    # value fails the read before any later value is inspected.
    nulls = np.zeros(len(values), dtype=np.bool_)
    for index, value in enumerate(values):
        if value is None:
            nulls[index] = True
        elif isinstance(value, str):
            consumption.consume_variable_width_value(len(value.encode("utf-8")))
            if binary:
                values[index] = _UnreadableValue(_invalid_source_representation())
        elif isinstance(value, bytes | bytearray | memoryview):
            consumption.consume_variable_width_value(len(value))
            values[index] = (
                bytes(value) if binary else _UnreadableValue(_invalid_source_representation())
            )
        else:
            raise DataLayerError("Variable-width field value has an invalid representation.")
    return nulls


def _invalid_source_representation() -> TechnicalFailure:
    return TechnicalFailure(
        "delivery_package_unreadable",
        "Delivery Package field value has an invalid source representation.",
    )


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
    try:
        return convert(value)
    except Exception as error:
        return _UnreadableValue(error)


def _time_text(value: object) -> object:
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _geometry_column(
    metadata: Mapping[str, object],
    geometry_value: _GeometryValues | None,
    consumption: _WorkloadConsumption,
) -> _GeometryColumn | None:
    if geometry_value is None:
        return None

    geometries = np.empty(len(geometry_value.wkb), dtype=object)
    states: list[_GeometryState] = []
    for index, (wkb, srs_id) in enumerate(
        zip(geometry_value.wkb, geometry_value.srs_ids, strict=True)
    ):
        geometries[index], state = _decoded_geometry(wkb, srs_id, consumption)
        states.append(state)
    # A read-only array keeps the Dataset immutable while Rules share its geometries.
    geometries.setflags(write=False)
    crs_value = metadata.get("crs")
    declared_type_value = metadata.get("geometry_type")
    return _GeometryColumn(
        crs=None if crs_value is None else str(crs_value),
        crs_status=_CrsStatus.MISSING if crs_value is None else _CrsStatus.USABLE,
        declared_type=None if declared_type_value is None else str(declared_type_value),
        geometries=geometries,
        states=tuple(states),
    )


def _decoded_geometry(
    wkb: object,
    srs_id: int | None,
    consumption: _WorkloadConsumption,
) -> tuple[BaseGeometry | None, _GeometryState]:
    if consumption.guard is not None:
        consumption.guard.check()
    if wkb is None:
        return None, _GeometryState(
            geometry_type=None,
            srs_id=None,
            is_null=True,
            is_empty=None,
            is_valid=None,
            has_z=None,
            has_m=None,
        )

    geometry = cast(BaseGeometry, from_wkb(wkb))
    consumption.consume_coordinates(int(get_num_coordinates(geometry)))
    return geometry, _GeometryState(
        geometry_type=geometry.geom_type,
        srs_id=srs_id,
        is_null=False,
        is_empty=bool(geometry.is_empty),
        is_valid=bool(geometry.is_valid),
        has_z=bool(geometry.has_z),
        has_m=bool(geometry.has_m),
    )
