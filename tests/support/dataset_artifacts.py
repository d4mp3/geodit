"""Dataset Artifact bytes written from Layers, fields, values, geometries and CRS."""

from __future__ import annotations

import sqlite3
import warnings
from collections.abc import Iterable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import numpy as np
import pyogrio.raw
import pytest
from numpy.typing import NDArray
from shapely import to_wkb
from shapely.geometry.base import BaseGeometry

type FieldValues = Sequence[object] | NDArray[np.generic]
type Geometries = Sequence[BaseGeometry | bytes | None] | NDArray[np.object_]

_SHAPEFILE_SUFFIXES = frozenset({".shp", ".shx", ".dbf", ".prj", ".cpg"})


@dataclass(frozen=True)
class Layer:
    """A Layer to write; `geometries=None` writes an attribute table without geometry.

    Field values given as a sequence become nullable columns where they hold None.
    A NumPy array is written as-is, which fixes its storage type; a masked array
    also writes its masked values as nulls.
    """

    name: str
    fields: Mapping[str, FieldValues] = field(default_factory=dict)
    geometries: Geometries | None = None
    geometry_type: str = "Unknown"
    crs: str | None = "EPSG:2180"


def geopackage(path: Path, *layers: Layer, spatial_index: bool = True) -> bytes:
    for index, layer in enumerate(layers):
        _write(
            path,
            layer,
            driver="GPKG",
            append=index > 0,
            # Without the R-tree, plain sqlite3 can rewrite geometry blobs: its triggers
            # call SpatiaLite functions that only GDAL registers.
            spatial_index=spatial_index,
        )
    return path.read_bytes()


def shapefile_members(directory: Path, *layers: Layer) -> dict[str, bytes]:
    """The archive members of one Shapefile per Layer, named after the Layer."""

    directory.mkdir(parents=True)
    for layer in layers:
        _write(directory / f"{layer.name}.shp", layer, driver="ESRI Shapefile")
    return {
        path.name: path.read_bytes()
        for path in sorted(directory.iterdir())
        if path.suffix.lower() in _SHAPEFILE_SUFFIXES
    }


def shapefile_zip(directory: Path, *layers: Layer) -> bytes:
    return zip_archive(shapefile_members(directory, *layers))


def zip_archive(
    members: Mapping[str, bytes] | Sequence[tuple[ZipInfo | str, bytes | Iterable[bytes]]],
) -> bytes:
    """A ZIP archive; content given as chunks is streamed, so it need not fit in memory."""

    buffer = BytesIO()
    entries = members.items() if isinstance(members, Mapping) else members
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        for member, content in entries:
            if isinstance(content, bytes):
                # Duplicate member names are deliberate inputs for archive-safety tests.
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", UserWarning)
                    archive.writestr(member, content)
                continue
            info = member if isinstance(member, ZipInfo) else ZipInfo(member)
            if not isinstance(member, ZipInfo):
                info.compress_type = ZIP_DEFLATED
            with archive.open(info, "w") as stream:
                for chunk in content:
                    stream.write(chunk)
    return buffer.getvalue()


def misread_field(
    monkeypatch: pytest.MonkeyPatch, field_name: str, values: NDArray[np.generic]
) -> None:
    """Make every native OGR read hand back `values` for the named field.

    GDAL coerces every stored value to its field type, so only a misread yields a value an
    adapter cannot canonicalise.
    """

    native_read = pyogrio.raw.read

    def read(*args: object, **kwargs: object) -> tuple[object, object, object, object]:
        metadata, fids, geometry, field_data = native_read(*args, **kwargs)
        replaced = list(field_data)
        # The native read returns fresh arrays, which the adapter may canonicalise in place.
        replaced[list(metadata["fields"]).index(field_name)] = values.copy()
        return metadata, fids, geometry, replaced

    monkeypatch.setattr(pyogrio.raw, "read", read)


def declare_json_column(path: Path, layer: str, column: str) -> None:
    # GDAL reports a text column as OFTString/OFSTJSON only when the gpkg_schema
    # extension registers it with the application/json MIME type.
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS gpkg_data_columns ("
            "table_name TEXT NOT NULL, column_name TEXT NOT NULL, name TEXT, title TEXT, "
            "description TEXT, mime_type TEXT, constraint_name TEXT, "
            "CONSTRAINT pk_gdc PRIMARY KEY (table_name, column_name))"
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS gpkg_extensions ("
            "table_name TEXT, column_name TEXT, extension_name TEXT NOT NULL, "
            "definition TEXT NOT NULL, scope TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO gpkg_extensions VALUES (?, NULL, ?, ?, ?)",
            (
                "gpkg_data_columns",
                "gpkg_schema",
                "http://www.geopackage.org/spec/#extension_schema",
                "read-write",
            ),
        )
        connection.execute(
            "INSERT INTO gpkg_data_columns (table_name, column_name, mime_type) VALUES (?, ?, ?)",
            (layer, column, "application/json"),
        )


def _write(
    path: Path,
    layer: Layer,
    *,
    driver: str,
    append: bool = False,
    spatial_index: bool = True,
) -> None:
    columns = [_column(values) for values in layer.fields.values()]
    masks = [mask for _, mask in columns]
    spatial: dict[str, object] = {}
    if layer.geometries is not None:
        spatial = {"geometry_type": layer.geometry_type, "crs": layer.crs}
        if not spatial_index:
            spatial["layer_options"] = {"SPATIAL_INDEX": "NO"}
    with warnings.catch_warnings():
        # A Layer without CRS is a deliberate input, not a writer mistake.
        warnings.filterwarnings("ignore", "'crs' was not provided", UserWarning)
        pyogrio.raw.write(
            path,
            None if layer.geometries is None else _geometries(layer.geometries),
            [values for values, _ in columns],
            list(layer.fields),
            field_mask=None if all(mask is None for mask in masks) else masks,
            # A Shapefile names its single Layer after the file.
            layer=layer.name if driver == "GPKG" else None,
            driver=driver,
            append=append,
            **spatial,
        )


def _geometries(geometries: Geometries) -> NDArray[np.object_]:
    if isinstance(geometries, np.ndarray):
        return geometries
    return np.asarray(
        [to_wkb(item) if isinstance(item, BaseGeometry) else item for item in geometries],
        dtype=object,
    )


def _column(values: FieldValues) -> tuple[NDArray[np.generic], NDArray[np.bool_] | None]:
    if isinstance(values, np.ma.MaskedArray):
        return np.ma.getdata(values), np.ma.getmaskarray(values)
    if isinstance(values, np.ndarray):
        return values, None
    present = [value for value in values if value is not None]
    dtype: type[np.generic] = np.object_
    filler: object = ""
    if present and all(isinstance(value, bool) for value in present):
        dtype, filler = np.bool_, False
    elif present and all(isinstance(value, int) for value in present):
        dtype, filler = np.int64, 0
    elif present and all(isinstance(value, float) for value in present):
        dtype, filler = np.float64, 0.0
    column = np.asarray([filler if value is None else value for value in values], dtype=dtype)
    if len(present) == len(values):
        return column, None
    return column, np.asarray([value is None for value in values], dtype=np.bool_)
