"""A test-only Dataset Artifact format whose adapter supplies only the seam's obligations.

The format is a magic line followed by UTF-8 JSON, read without OGR, so the adapter
conformance suite can show that Dataset Artifact reading needs nothing else from an
adapter.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from typing import Any, Literal

import numpy as np
import pytest
from numpy.typing import NDArray
from shapely import to_wkb
from shapely.geometry.base import BaseGeometry

from geolint_core._dataset import _DatasetArtifactReadingError, _LogicalType, _SourceType
from geolint_core._dataset_artifact._adapter import (
    _CrsDeclaration,
    _CrsEvidence,
    _DatasetArtifactAdapter,
    _DeclaredCounts,
    _RawColumn,
    _RawColumns,
    _RawGeometry,
)
from geolint_core._metering import _Meter
from support.dataset_artifacts import FieldValues, Layer

_MAGIC = b"GEOLINT-MINIMAL\n"
_LOGICAL_TYPES = {
    "bool": _LogicalType.BOOLEAN,
    "int64": _LogicalType.INTEGER,
    "float64": _LogicalType.REAL,
    "utf8": _LogicalType.STRING,
    "date32": _LogicalType.DATE,
}
# Column values the "reading library" hands back instead of the stored ones; see `misread`.
_MISREADS: dict[str, NDArray[np.generic]] = {}


def minimal_dataset_artifact(
    *layers: Layer, understate: Literal["fields", "features"] | None = None
) -> bytes:
    """Every Layer declares what it holds, or one less of what `understate` names."""

    document = {"layers": [_stored_layer(layer, understate) for layer in layers]}
    return _MAGIC + json.dumps(document, ensure_ascii=False).encode("utf-8")


def misread(monkeypatch: pytest.MonkeyPatch, field_name: str, values: NDArray[np.generic]) -> None:
    """Make every read hand back `values` for the named field, as a faulty library would."""

    monkeypatch.setitem(_MISREADS, field_name, values)


def _stored_layer(layer: Layer, understate: Literal["fields", "features"] | None) -> dict[str, Any]:
    columns = [_stored_column(name, values) for name, values in layer.fields.items()]
    wkb = None
    if layer.geometries is not None:
        wkb = [_stored_geometry(item) for item in layer.geometries]
    feature_count = len(columns[0]["values"]) if columns else len(wkb or ())
    return {
        "name": layer.name,
        "feature_count": feature_count,
        "declared_fields": len(columns) - (understate == "fields"),
        "declared_features": feature_count - (understate == "features"),
        "columns": columns,
        "geometry": None if wkb is None else {"crs": layer.crs, "wkb": wkb},
    }


def _stored_column(name: str, values: FieldValues) -> dict[str, Any]:
    if isinstance(values, np.ma.MaskedArray):
        mask = np.ma.getmaskarray(values)
        stored = [
            None if masked else value for value, masked in zip(values.data, mask, strict=True)
        ]
    else:
        stored = list(values)
    if any(isinstance(value, np.datetime64) for value in stored):
        return {
            "name": name,
            "type": "date32",
            "values": [None if value is None else str(value) for value in stored],
        }
    plain = [value.item() if isinstance(value, np.generic) else value for value in stored]
    present = [value for value in plain if value is not None]
    if present and all(isinstance(value, bool) for value in present):
        source_type = "bool"
    elif present and all(isinstance(value, int) for value in present):
        source_type = "int64"
    elif present and all(isinstance(value, float) for value in present):
        source_type = "float64"
    else:
        source_type = "utf8"
    return {"name": name, "type": source_type, "values": plain}


def _stored_geometry(item: BaseGeometry | bytes | None) -> str | None:
    if item is None:
        return None
    return (item if isinstance(item, bytes) else to_wkb(item)).hex()


class _MinimalDatasetArtifactAdapter:
    @property
    def format(self) -> str:
        return "minimal"

    @property
    def name(self) -> str:
        return "Minimal"

    def recognizes(self, source: bytes) -> bool:
        return source.startswith(_MAGIC)

    @contextmanager
    def open(self, source: bytes, meter: _Meter) -> Iterator[_OpenedMinimalDatasetArtifact]:
        try:
            document = json.loads(source[len(_MAGIC) :].decode("utf-8"))
            opened = _OpenedMinimalDatasetArtifact(document["layers"])
        except (KeyError, TypeError, ValueError) as error:
            raise _DatasetArtifactReadingError() from error
        yield opened


class _OpenedMinimalDatasetArtifact:
    def __init__(self, layers: Sequence[Mapping[str, Any]]) -> None:
        self._layers = {layer["name"]: layer for layer in layers}

    def layer_names(self) -> Sequence[str]:
        return tuple(self._layers)

    def declared_counts(self, layer_name: str) -> _DeclaredCounts:
        layer = self._layers[layer_name]
        return _DeclaredCounts(fields=layer["declared_fields"], features=layer["declared_features"])

    def read_columns(self, layer_name: str) -> _RawColumns:
        layer = self._layers[layer_name]
        return _RawColumns(
            feature_count=layer["feature_count"],
            columns=tuple(_raw_column(column) for column in layer["columns"]),
        )

    def read_geometry(self, layer_name: str) -> _RawGeometry | None:
        geometry = self._layers[layer_name]["geometry"]
        if geometry is None:
            return None
        crs = geometry["crs"]
        wkb = [None if item is None else bytes.fromhex(item) for item in geometry["wkb"]]
        return _RawGeometry(
            wkb=_object_array(wkb),
            crs=_CrsEvidence(
                declaration=_CrsDeclaration.ABSENT if crs is None else _CrsDeclaration.DECLARED,
                crs=crs,
            ),
        )


def _raw_column(column: Mapping[str, Any]) -> _RawColumn:
    name = column["name"]
    misread_values = _MISREADS.get(name)
    return _RawColumn(
        name=name,
        source_type=_SourceType(column["type"], "none"),
        logical_type=_LOGICAL_TYPES[column["type"]],
        values=_object_array(column["values"]) if misread_values is None else misread_values.copy(),
    )


def _object_array(values: Sequence[object]) -> NDArray[np.object_]:
    array = np.empty(len(values), dtype=object)
    array[:] = list(values)
    return array


MINIMAL_ADAPTER: _DatasetArtifactAdapter = _MinimalDatasetArtifactAdapter()
