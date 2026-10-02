from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from contextlib import closing
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pyogrio
from numpy.typing import NDArray
from pyogrio.errors import DataLayerError, DataSourceError
from shapely.errors import ShapelyError

from geolint_core import ResourceBudget, TechnicalFailure
from geolint_core._dataset import _LayerSnapshot
from geolint_core._dataset_artifact._adapter import _DatasetArtifactAdapter
from geolint_core._dataset_artifact._ogr import (
    _GeometryValues,
    preflight_layer_infos,
    read_layer,
)
from geolint_core._dataset_artifact._workload import _WorkloadConsumption, enforce_limit
from geolint_core._execution import _ExecutionGuard

# SQLite 3 magic header and offset 68 (Application ID per OGC 12-128r14).
# Fast byte checks reject invalid files before disk I/O or GDAL initialization.
_SQLITE_HEADER = b"SQLite format 3\x00"
_SQLITE_APPLICATION_ID_OFFSET = 68
_GEOPACKAGE_APPLICATION_IDS = frozenset({b"GP10", b"GP11", b"GPKG"})
_RESERVED_GEOPACKAGE_BINARY_FLAGS = 0b11000000


def _recognizes(source: bytes) -> bool:
    return source.startswith(_SQLITE_HEADER)


def _read(
    source: bytes,
    resource_budget: ResourceBudget,
    guard: _ExecutionGuard | None,
) -> tuple[_LayerSnapshot, ...]:
    application_id_end = _SQLITE_APPLICATION_ID_OFFSET + 4
    if len(source) < application_id_end:
        raise TechnicalFailure(
            "delivery_package_unreadable",
            "GeoPackage Delivery Package could not be read completely.",
        )
    if source[_SQLITE_APPLICATION_ID_OFFSET:application_id_end] not in _GEOPACKAGE_APPLICATION_IDS:
        raise TechnicalFailure(
            "unsupported_package_format",
            "Delivery Package content is not a supported format.",
        )

    try:
        with TemporaryDirectory(prefix="geolint-") as temporary_directory:
            package_path = Path(temporary_directory, "delivery-package.gpkg")
            package_path.write_bytes(source)
            if guard is not None:
                guard.check()
            discovered_layers = pyogrio.list_layers(package_path)
            if guard is not None:
                guard.check()
            enforce_limit(
                len(discovered_layers),
                resource_budget.max_layers,
                "layer",
            )
            layer_names = tuple(str(layer_metadata[0]) for layer_metadata in discovered_layers)
            layer_infos = preflight_layer_infos(
                tuple((package_path, layer_name) for layer_name in layer_names),
                resource_budget,
                guard,
            )
            consumption = _WorkloadConsumption(resource_budget, guard)
            return tuple(
                read_layer(
                    package_path,
                    layer_name,
                    consumption=consumption,
                    read_geometry_values=partial(
                        _read_geometry_values,
                        package_path=package_path,
                        layer_name=layer_name,
                        layer_info=layer_info,
                        guard=guard,
                    ),
                )
                for layer_name, layer_info in zip(layer_names, layer_infos, strict=True)
            )
    except (
        DataLayerError,
        DataSourceError,
        OSError,
        ShapelyError,
        sqlite3.Error,
    ) as error:
        raise TechnicalFailure(
            "delivery_package_unreadable",
            "GeoPackage Delivery Package could not be read completely.",
        ) from error


def _read_geometry_values(
    fids: NDArray[np.generic],
    ogr_geometry_value: object,
    *,
    package_path: Path,
    layer_name: str,
    layer_info: Mapping[str, object],
    guard: _ExecutionGuard | None,
) -> _GeometryValues | None:
    if ogr_geometry_value is None:
        return None

    fid_column = layer_info.get("fid_column")
    geometry_column = layer_info.get("geometry_name")
    if not isinstance(fid_column, str) or not isinstance(geometry_column, str):
        raise DataLayerError("GeoPackage layer metadata is incomplete.")

    query = (
        f"SELECT {_quote_identifier(fid_column)}, {_quote_identifier(geometry_column)} "
        f"FROM {_quote_identifier(layer_name)}"
    )
    with closing(sqlite3.connect(package_path)) as connection:
        registered_srs_rows = connection.execute(
            "SELECT srs_id FROM gpkg_geometry_columns WHERE table_name = ? AND column_name = ?",
            (layer_name, geometry_column),
        ).fetchall()
        if len(registered_srs_rows) != 1:
            raise DataLayerError("GeoPackage geometry metadata is incomplete or ambiguous.")
        registered_srs_id = int(registered_srs_rows[0][0])
        source_geometry_by_fid: dict[int, tuple[bytes | None, int | None]] = {}
        for fid, value in connection.execute(query):
            if guard is not None:
                guard.check()
            source_geometry_by_fid[int(fid)] = _extract_geopackage_geometry(value)
    try:
        ordered_geometries = []
        for fid in fids:
            if guard is not None:
                guard.check()
            ordered_geometries.append(source_geometry_by_fid[int(fid)])
    except (KeyError, TypeError, ValueError) as error:
        raise DataLayerError("GeoPackage feature order could not be reconstructed.") from error
    if any(
        geometry[1] is not None and geometry[1] != registered_srs_id
        for geometry in ordered_geometries
    ):
        raise DataLayerError("GeoPackage geometry SRS identifier is inconsistent.")
    return _GeometryValues(
        values=np.asarray([geometry[0] for geometry in ordered_geometries], dtype=object),
        srs_ids=tuple(geometry[1] for geometry in ordered_geometries),
    )


def _quote_identifier(identifier: str) -> str:
    quote = chr(34)
    return quote + identifier.replace(quote, quote * 2) + quote


def _extract_geopackage_geometry(
    value: object,
) -> tuple[bytes | None, int | None]:
    # OGC GeoPackage Standard (clause 2.1.3): Binary geometry header parsing.
    # [0..1] 'GP', [2] version 0, [3] flags (bit 0: endianness, bits 1..3: envelope size).
    # [4..7] 32-bit SRS ID, followed by optional envelope coords (8 bytes each), then WKB.
    if value is None:
        return None, None
    if not isinstance(value, bytes):
        raise DataLayerError("GeoPackage geometry value is not binary.")
    if len(value) < 8 or value[:2] != b"GP" or value[2] != 0:
        raise DataLayerError("GeoPackage geometry header is invalid.")

    flags = value[3]
    if flags & _RESERVED_GEOPACKAGE_BINARY_FLAGS:
        raise DataLayerError("GeoPackage geometry flags are invalid.")
    srs_id = int.from_bytes(
        value[4:8],
        byteorder="little" if flags & 1 else "big",
        signed=True,
    )
    # Bits 1..3 encode the envelope indicator per OGC Table 6 (0=none, 1=2D [4 coords],
    # 2/3=3D [6 coords], 4=4D [8 coords]). Indicators 5..7 are undefined/invalid.
    envelope_indicator = (flags >> 1) & 0b111
    envelope_coordinate_count = {0: 0, 1: 4, 2: 6, 3: 6, 4: 8}.get(envelope_indicator)
    if envelope_coordinate_count is None:
        raise DataLayerError("GeoPackage geometry envelope is invalid.")
    wkb_offset = 8 + envelope_coordinate_count * 8
    if len(value) <= wkb_offset:
        raise DataLayerError("GeoPackage geometry payload is incomplete.")
    return value[wkb_offset:], srs_id


ADAPTER = _DatasetArtifactAdapter(format="geopackage", recognizes=_recognizes, read=_read)
