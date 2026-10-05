"""Everything a Dataset Artifact adapter must supply, and nothing more.

An adapter recognises its format and, once opened, supplies a layer inventory with
declared field and feature counts, raw columns with source types in its own format's
vocabulary, raw geometry and CRS evidence. Dataset Artifact reading does everything
format-independent: metering, value canonicalisation, geometry decoding, CRS status and
turning reading errors into Technical Failures.

An adapter signals unreadable content by raising `_DatasetArtifactReadingError`, and no
reading-library exception may cross this seam. The meter it is given lets it charge
work that only its format has, such as archive expansion; nothing obliges it to.
"""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

import numpy as np
from numpy.typing import NDArray

from geolint_core._dataset import _LogicalType, _SourceType
from geolint_core._metering import _Meter


@dataclass(frozen=True)
class _DeclaredCounts:
    """What a Layer declares before any of its data is read.

    Reading charges these counts before materialising the Layer and rejects a Layer that
    then holds more. `features` is None when the format cannot declare a count.
    """

    fields: int
    features: int | None


@dataclass(frozen=True)
class _RawColumn:
    """One field's values as the format stores them, one per feature.

    None, NaN and NaT mark nulls. Reading takes ownership of `values` and may
    canonicalise them in place, so every read must hand over fresh arrays.
    `logical_type` is what `source_type` means, or None when no Rule can interpret it.
    """

    name: str
    source_type: _SourceType
    logical_type: _LogicalType | None
    values: NDArray[np.generic]


@dataclass(frozen=True)
class _RawColumns:
    feature_count: int
    columns: tuple[_RawColumn, ...]


class _CrsDeclaration(StrEnum):
    ABSENT = "absent"
    # The source declares a CRS its format cannot interpret.
    UNUSABLE = "unusable"
    DECLARED = "declared"


@dataclass(frozen=True)
class _CrsEvidence:
    """What the source declares about its CRS, and the CRS its reading library resolved."""

    declaration: _CrsDeclaration
    crs: str | None


@dataclass(frozen=True)
class _RawGeometry:
    """WKB per feature, None for a null geometry."""

    wkb: NDArray[np.object_]
    crs: _CrsEvidence


class _OpenedDatasetArtifact(Protocol):
    """An open Dataset Artifact, read one call at a time so each limit fires in order.

    Reading lists the Layers, asks for every Layer's declared counts, then reads each
    Layer in turn: its columns, then its geometry.
    """

    def layer_names(self) -> Sequence[str]: ...

    def declared_counts(self, layer_name: str) -> _DeclaredCounts: ...

    def read_columns(self, layer_name: str) -> _RawColumns: ...

    def read_geometry(self, layer_name: str) -> _RawGeometry | None: ...


class _DatasetArtifactAdapter(Protocol):
    @property
    def format(self) -> str:
        """The format identifier that Result Provenance records."""
        ...

    @property
    def name(self) -> str:
        """The format as diagnostics name it."""
        ...

    def recognizes(self, source: bytes) -> bool:
        """A cheap signature check only.

        Content that matches but cannot be read must still fail once opened, not fall
        through to another adapter.
        """
        ...

    def open(
        self, source: bytes, meter: _Meter
    ) -> AbstractContextManager[_OpenedDatasetArtifact]: ...
