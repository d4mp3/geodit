from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class _FactKind(StrEnum):
    LAYER_PRESENT = "layer_present"
    FIELD_PRESENT = "field_present"
    CRS_PRESENT = "crs_present"
    CRS_MATCHES = "crs_matches"
    GEOMETRY_USABLE = "geometry_usable"
    GEOMETRY_VALID = "geometry_valid"
    COORDINATE_IN_RANGE = "coordinate_in_range"


@dataclass(frozen=True, order=True)
class _Fact:
    kind: _FactKind
    selectors: tuple[str, ...]

    @property
    def layer(self) -> str:
        return self.selectors[0]


def _layer_fact(layer: str) -> _Fact:
    return _Fact(_FactKind.LAYER_PRESENT, (layer,))


def _field_fact(layer: str, field: str) -> _Fact:
    return _Fact(_FactKind.FIELD_PRESENT, (layer, field))


def _coordinate_range_fact(layer: str) -> _Fact:
    return _Fact(_FactKind.COORDINATE_IN_RANGE, (layer,))


def _spatial_requirements(layer: str) -> tuple[_Fact, ...]:
    return (
        _layer_fact(layer),
        _Fact(_FactKind.CRS_MATCHES, (layer,)),
        _Fact(_FactKind.GEOMETRY_USABLE, (layer,)),
        _Fact(_FactKind.GEOMETRY_VALID, (layer,)),
    )
