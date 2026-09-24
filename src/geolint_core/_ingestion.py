from __future__ import annotations

import sqlite3
from collections.abc import Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast

import numpy as np
import pyogrio
import pyogrio.raw
from numpy.typing import NDArray
from pyogrio.errors import DataLayerError, DataSourceError
from shapely import from_wkb
from shapely.errors import ShapelyError
from shapely.geometry.base import BaseGeometry

from geolint_core import TechnicalFailure

# SQLite 3 magic header and offset 68 (Application ID per OGC 12-128r14).
# Fast byte checks reject invalid files before disk I/O or GDAL initialization.
_SQLITE_HEADER = b"SQLite format 3\x00"
_SQLITE_APPLICATION_ID_OFFSET = 68
_GEOPACKAGE_APPLICATION_IDS = frozenset({b"GP10", b"GP11", b"GPKG"})
_RESERVED_GEOPACKAGE_BINARY_FLAGS = 0b11000000


@dataclass(frozen=True)
class _FieldSnapshot:
    name: str
    ogr_type: str
    ogr_subtype: str
    values: NDArray[np.generic]


@dataclass(frozen=True)
class _GeometryState:
    geometry_type: str | None
    srs_id: int | None
    is_null: bool
    is_empty: bool | None
    is_valid: bool | None
    has_z: bool | None
    has_m: bool | None


@dataclass(frozen=True)
class _GeometryColumnSnapshot:
    crs: str | None
    declared_type: str | None
    values: NDArray[np.object_]
    states: tuple[_GeometryState, ...]


@dataclass(frozen=True)
class _GeometryValues:
    values: NDArray[np.object_]
    srs_ids: tuple[int | None, ...]


@dataclass(frozen=True)
class _LayerSnapshot:
    name: str
    fields: tuple[_FieldSnapshot, ...]
    feature_count: int
    geometry: _GeometryColumnSnapshot | None


@dataclass(frozen=True)
class _DeliverySnapshot:
    format: str
    layers: tuple[_LayerSnapshot, ...]


def ingest_delivery_package(source: bytes) -> _DeliverySnapshot:
    """Load one complete Delivery Package snapshot or raise a Technical Failure."""

    if not source.startswith(_SQLITE_HEADER):
        raise TechnicalFailure(
            "unsupported_delivery_package",
            "Delivery Package content is not a supported format.",
        )
    application_id_end = _SQLITE_APPLICATION_ID_OFFSET + 4
    if len(source) < application_id_end:
        raise TechnicalFailure(
            "delivery_package_unreadable",
            "GeoPackage Delivery Package could not be read completely.",
        )
    if source[_SQLITE_APPLICATION_ID_OFFSET:application_id_end] not in _GEOPACKAGE_APPLICATION_IDS:
        raise TechnicalFailure(
            "unsupported_delivery_package",
            "Delivery Package content is not a supported format.",
        )

    try:
        with TemporaryDirectory(prefix="geolint-") as temporary_directory:
            package_path = Path(temporary_directory, "delivery-package.gpkg")
            package_path.write_bytes(source)
            discovered_layers = pyogrio.list_layers(package_path)
            layers = tuple(
                _read_layer(package_path, str(layer_metadata[0]))
                for layer_metadata in discovered_layers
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

    return _DeliverySnapshot(format="geopackage", layers=layers)


def _read_layer(package_path: Path, layer_name: str) -> _LayerSnapshot:
    metadata_value, fids_value, geometry_value, field_data_value = pyogrio.raw.read(
        package_path,
        layer=layer_name,
        return_fids=True,
    )
    metadata = cast(Mapping[str, object], metadata_value)
    layer_info = cast(
        Mapping[str, object],
        pyogrio.read_info(package_path, layer=layer_name),
    )
    field_names = cast(Sequence[object], metadata["fields"])
    field_types = cast(Sequence[object], metadata["ogr_types"])
    field_subtypes = cast(Sequence[object], metadata["ogr_subtypes"])
    field_data = cast(Sequence[NDArray[np.generic]], field_data_value)
    fields: list[_FieldSnapshot] = []
    for field_name, field_type, field_subtype, values in zip(
        field_names,
        field_types,
        field_subtypes,
        field_data,
        strict=True,
    ):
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

    fids = cast(NDArray[np.generic], fids_value)
    geometry_values = _read_geopackage_geometry_values(
        package_path,
        layer_name,
        layer_info,
        fids,
        geometry_value,
    )
    return _LayerSnapshot(
        name=layer_name,
        fields=tuple(fields),
        feature_count=len(fids),
        geometry=_geometry_snapshot(metadata, geometry_values),
    )


def _read_geopackage_geometry_values(
    package_path: Path,
    layer_name: str,
    layer_info: Mapping[str, object],
    fids: NDArray[np.generic],
    ogr_geometry_value: object,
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
        source_geometry_by_fid = {
            int(fid): _extract_geopackage_geometry(value)
            for fid, value in connection.execute(query)
        }
    try:
        ordered_geometries = [source_geometry_by_fid[int(fid)] for fid in fids]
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


def _geometry_snapshot(
    metadata: Mapping[str, object],
    geometry_value: _GeometryValues | None,
) -> _GeometryColumnSnapshot | None:
    if geometry_value is None:
        return None

    values = geometry_value.values
    states = tuple(
        _geometry_state(value, srs_id)
        for value, srs_id in zip(values, geometry_value.srs_ids, strict=True)
    )
    values.setflags(write=False)
    crs_value = metadata.get("crs")
    declared_type_value = metadata.get("geometry_type")
    return _GeometryColumnSnapshot(
        crs=None if crs_value is None else str(crs_value),
        declared_type=None if declared_type_value is None else str(declared_type_value),
        values=values,
        states=states,
    )


def _geometry_state(value: object, srs_id: int | None) -> _GeometryState:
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
    return _GeometryState(
        geometry_type=geometry.geom_type,
        srs_id=srs_id,
        is_null=False,
        is_empty=bool(geometry.is_empty),
        is_valid=bool(geometry.is_valid),
        has_z=bool(geometry.has_z),
        has_m=bool(geometry.has_m),
    )
