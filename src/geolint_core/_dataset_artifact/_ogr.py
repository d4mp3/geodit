from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import numpy as np
import pyogrio
import pyogrio.raw
from numpy.typing import NDArray
from pyogrio.errors import DataLayerError
from shapely import from_wkb, get_num_coordinates
from shapely.geometry.base import BaseGeometry

from geolint_core import ResourceBudget
from geolint_core._dataset import (
    _CrsStatus,
    _FieldSnapshot,
    _GeometryColumnSnapshot,
    _GeometryState,
    _LayerSnapshot,
)
from geolint_core._dataset_artifact._workload import _WorkloadConsumption, enforce_limit
from geolint_core._execution import _ExecutionGuard


@dataclass(frozen=True)
class _GeometryValues:
    values: NDArray[np.object_]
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
) -> _LayerSnapshot:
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
    fields: list[_FieldSnapshot] = []
    for field_name, field_type, field_subtype, values in zip(
        field_names,
        field_types,
        field_subtypes,
        field_data,
        strict=True,
    ):
        if consumption.guard is not None:
            consumption.guard.check()
        _consume_variable_width_values(values, str(field_type), consumption)
        # Mark NumPy buffer read-only to preserve immutable snapshot semantics.
        values.setflags(write=False)
        fields.append(
            _FieldSnapshot(
                name=str(field_name),
                ogr_type=str(field_type),
                ogr_subtype=str(field_subtype),
                values=values,
            )
        )

    return _LayerSnapshot(
        name=layer_name,
        fields=tuple(fields),
        feature_count=len(fids),
        geometry=_geometry_snapshot(
            metadata,
            read_geometry_values(fids, geometry_value),
            consumption,
        ),
    )


def _consume_variable_width_values(
    values: NDArray[np.generic],
    ogr_type: str,
    consumption: _WorkloadConsumption,
) -> None:
    if ogr_type not in {"OFTString", "OFTWideString", "OFTBinary"}:
        return
    for value in values:
        if value is None:
            continue
        if isinstance(value, str):
            value_bytes = len(value.encode("utf-8"))
        elif isinstance(value, bytes | bytearray | memoryview):
            value_bytes = len(value)
        else:
            raise DataLayerError("Variable-width field value has an invalid representation.")
        consumption.consume_variable_width_value(value_bytes)


def _geometry_snapshot(
    metadata: Mapping[str, object],
    geometry_value: _GeometryValues | None,
    consumption: _WorkloadConsumption,
) -> _GeometryColumnSnapshot | None:
    if geometry_value is None:
        return None

    values = geometry_value.values
    states = tuple(
        _geometry_state(value, srs_id, consumption)
        for value, srs_id in zip(values, geometry_value.srs_ids, strict=True)
    )
    values.setflags(write=False)
    crs_value = metadata.get("crs")
    declared_type_value = metadata.get("geometry_type")
    return _GeometryColumnSnapshot(
        crs=None if crs_value is None else str(crs_value),
        crs_status=_CrsStatus.MISSING if crs_value is None else _CrsStatus.USABLE,
        declared_type=None if declared_type_value is None else str(declared_type_value),
        values=values,
        states=states,
    )


def _geometry_state(
    value: object,
    srs_id: int | None,
    consumption: _WorkloadConsumption,
) -> _GeometryState:
    if consumption.guard is not None:
        consumption.guard.check()
    if value is None:
        return _GeometryState(
            geometry_type=None,
            srs_id=None,
            is_null=True,
            is_empty=None,
            is_valid=None,
            has_z=None,
            has_m=None,
        )

    geometry = cast(BaseGeometry, from_wkb(value))
    consumption.consume_coordinates(int(get_num_coordinates(geometry)))
    return _GeometryState(
        geometry_type=geometry.geom_type,
        srs_id=srs_id,
        is_null=False,
        is_empty=bool(geometry.is_empty),
        is_valid=bool(geometry.is_valid),
        has_z=bool(geometry.has_z),
        has_m=bool(geometry.has_m),
    )
