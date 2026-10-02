from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np
    from numpy.typing import NDArray


class _CrsStatus(StrEnum):
    MISSING = "missing"
    UNUSABLE = "unusable"
    USABLE = "usable"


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
    crs_status: _CrsStatus
    declared_type: str | None
    values: NDArray[np.object_]
    states: tuple[_GeometryState, ...]


@dataclass(frozen=True)
class _LayerSnapshot:
    name: str
    fields: tuple[_FieldSnapshot, ...]
    feature_count: int
    geometry: _GeometryColumnSnapshot | None


@dataclass(frozen=True)
class _Dataset:
    format: str
    content_sha256: str
    layers: tuple[_LayerSnapshot, ...]
