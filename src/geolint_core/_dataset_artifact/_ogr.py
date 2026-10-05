"""What the OGR adapter family (GeoPackage and Shapefile ZIP) shares; no seam obligation."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast

import numpy as np
import pyogrio
import pyogrio.raw
from numpy.typing import NDArray
from pyogrio.errors import DataLayerError, DataSourceError

from geolint_core._dataset import _DatasetArtifactReadingError, _LogicalType
from geolint_core._dataset_artifact._adapter import _DeclaredCounts, _RawColumn, _RawColumns
from geolint_core._source_type import SourceType

# A text value its declared encoding cannot decode fails the whole native read, so pyogrio
# raises a plain UnicodeDecodeError for unreadable content.
OGR_READING_ERRORS: tuple[type[Exception], ...] = (
    DataLayerError,
    DataSourceError,
    UnicodeDecodeError,
)


@contextmanager
def reading_errors_translated(reading_errors: tuple[type[Exception], ...]) -> Iterator[None]:
    try:
        yield
    except reading_errors as error:
        raise _DatasetArtifactReadingError() from error


@contextmanager
def temporary_directory(reading_errors: tuple[type[Exception], ...]) -> Iterator[Path]:
    """A directory for the files OGR opens; failing to create or remove it is unreadable."""

    with reading_errors_translated(reading_errors):
        directory = TemporaryDirectory(prefix="geolint-")
    try:
        yield Path(directory.name)
    finally:
        with reading_errors_translated(reading_errors):
            directory.cleanup()


def read_ogr_layer_info(path: Path, layer_name: str) -> Mapping[str, object]:
    return cast(Mapping[str, object], pyogrio.read_info(path, layer=layer_name))


def ogr_declared_counts(info: Mapping[str, object]) -> _DeclaredCounts:
    feature_count = info.get("features")
    return _DeclaredCounts(
        fields=len(cast(Sequence[object], info["fields"])),
        # pyogrio reads at most the declared count, which it reports as -1 when the
        # driver cannot state one.
        features=(
            feature_count
            if isinstance(feature_count, int) and not isinstance(feature_count, bool)
            else None
        ),
    )


@dataclass(frozen=True)
class OgrLayerRead:
    columns: _RawColumns
    fids: NDArray[np.generic]
    geometry: NDArray[np.object_] | None
    crs: str | None


class LatestOgrLayerRead:
    """One native read yields a Layer's columns and geometry, which reading asks for in turn."""

    def __init__(self) -> None:
        self._latest: tuple[str, OgrLayerRead] | None = None

    def read(self, path: Path, layer_name: str) -> OgrLayerRead:
        layer_read = read_ogr_layer(path, layer_name)
        self._latest = (layer_name, layer_read)
        return layer_read

    def of(self, layer_name: str) -> OgrLayerRead:
        if self._latest is None or self._latest[0] != layer_name:
            raise AssertionError(f"Layer {layer_name!r} geometry is read after its columns")
        return self._latest[1]


def read_ogr_layer(path: Path, layer_name: str) -> OgrLayerRead:
    metadata_value, fids_value, geometry_value, field_data_value = pyogrio.raw.read(
        path,
        layer=layer_name,
        return_fids=True,
    )
    metadata = cast(Mapping[str, object], metadata_value)
    fids = cast(NDArray[np.generic], fids_value)
    columns = tuple(
        _raw_column(str(name), SourceType(str(field_type), str(subtype)), values)
        for name, field_type, subtype, values in zip(
            cast(Sequence[object], metadata["fields"]),
            cast(Sequence[object], metadata["ogr_types"]),
            cast(Sequence[object], metadata["ogr_subtypes"]),
            cast(Sequence[NDArray[np.generic]], field_data_value),
            strict=True,
        )
    )
    crs = metadata.get("crs")
    return OgrLayerRead(
        columns=_RawColumns(feature_count=len(fids), columns=columns),
        fids=fids,
        geometry=cast(NDArray[np.object_] | None, geometry_value),
        crs=None if crs is None else str(crs),
    )


def _raw_column(name: str, source_type: SourceType, values: NDArray[np.generic]) -> _RawColumn:
    return _RawColumn(
        name=name,
        source_type=source_type,
        logical_type=_LOGICAL_TYPES.get((source_type.name, source_type.subtype)),
        values=values,
    )


# Result schema version 2 certifies this mapping through field_types' `actual_type`; an
# OGR type and subtype pair missing here has no logical type.
_LOGICAL_TYPES: dict[tuple[str, str | None], _LogicalType] = {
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
