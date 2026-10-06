from __future__ import annotations

import sqlite3
from collections.abc import Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from pathlib import Path

import numpy as np
import pyogrio
from numpy.typing import NDArray

from geolint_core._dataset import _DatasetArtifactReadingError
from geolint_core._dataset_artifact._adapter import (
    _CrsDeclaration,
    _CrsEvidence,
    _DeclaredCounts,
    _RawColumns,
    _RawGeometry,
)
from geolint_core._dataset_artifact._ogr import (
    OGR_READING_ERRORS,
    LatestOgrLayerRead,
    ogr_declared_counts,
    read_ogr_layer_info,
    reading_errors_translated,
    temporary_directory,
)
from geolint_core._metering import _Meter

# SQLite 3 magic header and offset 68 (Application ID per OGC 12-128r14).
# Fast byte checks reject invalid files before disk I/O or GDAL initialization.
_SQLITE_HEADER = b"SQLite format 3\x00"
_SQLITE_APPLICATION_ID_OFFSET = 68
_SQLITE_APPLICATION_ID_END = _SQLITE_APPLICATION_ID_OFFSET + 4
_GEOPACKAGE_APPLICATION_IDS = frozenset({b"GP10", b"GP11", b"GPKG"})
_RESERVED_GEOPACKAGE_BINARY_FLAGS = 0b11000000
_READING_ERRORS: tuple[type[Exception], ...] = (*OGR_READING_ERRORS, OSError, sqlite3.Error)


class _GeoPackageAdapter:
    @property
    def format(self) -> str:
        return "geopackage"

    def recognizes(self, source: bytes) -> bool:
        # A SQLite database too short to hold an Application ID is a GeoPackage that
        # cannot be read; one with another Application ID is not a GeoPackage at all.
        return source.startswith(_SQLITE_HEADER) and (
            len(source) < _SQLITE_APPLICATION_ID_END
            or source[_SQLITE_APPLICATION_ID_OFFSET:_SQLITE_APPLICATION_ID_END]
            in _GEOPACKAGE_APPLICATION_IDS
        )

    @contextmanager
    def open(self, source: bytes, meter: _Meter) -> Iterator[_OpenedGeoPackage]:
        if len(source) < _SQLITE_APPLICATION_ID_END:
            raise _DatasetArtifactReadingError()
        with temporary_directory(_READING_ERRORS) as directory:
            path = directory / "dataset-artifact.gpkg"
            with reading_errors_translated(_READING_ERRORS):
                path.write_bytes(source)
            yield _OpenedGeoPackage(path, meter)


class _OpenedGeoPackage:
    def __init__(self, path: Path, meter: _Meter) -> None:
        self._path = path
        self._meter = meter
        self._layer_infos: dict[str, Mapping[str, object]] = {}
        self._latest_read = LatestOgrLayerRead()

    def layer_names(self) -> Sequence[str]:
        with reading_errors_translated(_READING_ERRORS):
            discovered_layers = pyogrio.list_layers(self._path)
        return tuple(str(layer_metadata[0]) for layer_metadata in discovered_layers)

    def declared_counts(self, layer_name: str) -> _DeclaredCounts:
        with reading_errors_translated(_READING_ERRORS):
            info = read_ogr_layer_info(self._path, layer_name)
        # The geometry query needs the FID and geometry column names it states.
        self._layer_infos[layer_name] = info
        return ogr_declared_counts(info)

    def read_columns(self, layer_name: str) -> _RawColumns:
        with reading_errors_translated(_READING_ERRORS):
            return self._latest_read.read(self._path, layer_name).columns

    def read_geometry(self, layer_name: str) -> _RawGeometry | None:
        layer_read = self._latest_read.of(layer_name)
        if layer_read.geometry is None:
            return None
        # OGR hands back WKB without the GeoPackage header, whose SRS identifier must match
        # the column's, so geometry is read again from SQLite in the native read's FID order.
        with reading_errors_translated(_READING_ERRORS):
            wkb = self._geometry_wkb(layer_name, layer_read.fids)
        return _RawGeometry(
            wkb=wkb,
            crs=_CrsEvidence(
                declaration=(
                    _CrsDeclaration.ABSENT if layer_read.crs is None else _CrsDeclaration.DECLARED
                ),
                crs=layer_read.crs,
            ),
        )

    def _geometry_wkb(self, layer_name: str, fids: NDArray[np.generic]) -> NDArray[np.object_]:
        info = self._layer_infos[layer_name]
        fid_column = info.get("fid_column")
        geometry_column = info.get("geometry_name")
        if not isinstance(fid_column, str) or not isinstance(geometry_column, str):
            raise _DatasetArtifactReadingError()

        query = (
            f"SELECT {_quote_identifier(fid_column)}, {_quote_identifier(geometry_column)} "
            f"FROM {_quote_identifier(layer_name)}"
        )
        with closing(sqlite3.connect(self._path)) as connection:
            registered_srs_rows = connection.execute(
                "SELECT srs_id FROM gpkg_geometry_columns WHERE table_name = ? AND column_name = ?",
                (layer_name, geometry_column),
            ).fetchall()
            # SQLite column affinity does not stop a non-integer srs_id.
            if len(registered_srs_rows) != 1 or not isinstance(registered_srs_rows[0][0], int):
                raise _DatasetArtifactReadingError()
            registered_srs_id = registered_srs_rows[0][0]
            source_geometry_by_fid: dict[int, tuple[bytes | None, int | None]] = {}
            for fid, value in connection.execute(query):
                self._meter.charge_work()
                source_geometry_by_fid[int(fid)] = _extract_geopackage_geometry(value)
        try:
            ordered_geometries = []
            for fid in fids:
                self._meter.charge_work()
                ordered_geometries.append(source_geometry_by_fid[int(fid)])
        except (KeyError, TypeError, ValueError) as error:
            raise _DatasetArtifactReadingError() from error
        # A geometry in another SRS than its column registers would make the CRS ambiguous.
        if any(
            geometry[1] is not None and geometry[1] != registered_srs_id
            for geometry in ordered_geometries
        ):
            raise _DatasetArtifactReadingError()
        return np.asarray([geometry[0] for geometry in ordered_geometries], dtype=object)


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
        raise _DatasetArtifactReadingError()
    if len(value) < 8 or value[:2] != b"GP" or value[2] != 0:
        raise _DatasetArtifactReadingError()

    flags = value[3]
    if flags & _RESERVED_GEOPACKAGE_BINARY_FLAGS:
        raise _DatasetArtifactReadingError()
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
        raise _DatasetArtifactReadingError()
    wkb_offset = 8 + envelope_coordinate_count * 8
    if len(value) <= wkb_offset:
        raise _DatasetArtifactReadingError()
    return value[wkb_offset:], srs_id


ADAPTER = _GeoPackageAdapter()
