from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property
from math import isfinite
from typing import TYPE_CHECKING, cast

from geolint_core._validation_contract._specification import _BoundaryDefinition, _Rejection

if TYPE_CHECKING:
    from shapely.geometry.base import BaseGeometry


@dataclass(frozen=True)
class _Boundary:
    bbox: tuple[float, float, float, float]
    wkt_geometry: BaseGeometry | None = None

    @cached_property
    def geometry(self) -> BaseGeometry:
        # A bbox Boundary builds its polygon on first use in evaluation, so checking a
        # Validation Contract that declares only a bbox does not import Shapely.
        if self.wkt_geometry is not None:
            return self.wkt_geometry
        from shapely.geometry import box

        return box(*self.bbox)


def parse_boundary(
    specification: _BoundaryDefinition, value: object, path: str
) -> _Boundary | tuple[_Rejection, str]:
    """Build the Boundary, or name the one rejection and its path.

    The geometry that passed the checks is the one built, so checking and building
    cannot disagree.
    """

    if not isinstance(value, dict):
        return specification.invalid, path
    definition = cast(dict[object, object], value)
    if set(definition) == {"bbox"}:
        return _parse_bbox(specification, definition["bbox"], f"{path}.bbox")
    if set(definition) == {"wkt"}:
        return _parse_wkt(specification, definition["wkt"], f"{path}.wkt")
    return specification.not_exactly_one, path


def _parse_bbox(
    specification: _BoundaryDefinition, bbox: object, path: str
) -> _Boundary | tuple[_Rejection, str]:
    if (
        isinstance(bbox, list)
        and len(bbox) == 4
        and all(_is_finite_number(value) for value in bbox)
        and cast(float, bbox[0]) < cast(float, bbox[2])
        and cast(float, bbox[1]) < cast(float, bbox[3])
    ):
        minx, miny, maxx, maxy = (float(value) for value in cast(list[int | float], bbox))
        return _Boundary((minx, miny, maxx, maxy))
    return specification.invalid_bbox, path


def _is_finite_number(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, int | float) and isfinite(value)


def _parse_wkt(
    specification: _BoundaryDefinition, boundary_wkt: object, path: str
) -> _Boundary | tuple[_Rejection, str]:
    if not isinstance(boundary_wkt, str):
        return specification.wkt_not_text, path
    from shapely import get_coordinates, wkt
    from shapely.errors import ShapelyError
    from shapely.geometry import MultiPolygon, Polygon

    try:
        geometry = wkt.loads(boundary_wkt)
    except ShapelyError:
        return specification.malformed_wkt, path
    if not isinstance(geometry, Polygon | MultiPolygon):
        return specification.wkt_not_polygonal, path
    if _count_geometry_coordinate_positions(geometry) > specification.wkt_coordinate_limit:
        return specification.wkt_too_large, path
    if (
        geometry.is_empty
        or not geometry.is_valid
        or geometry.has_z
        or geometry.has_m
        or not all(isfinite(float(value)) for point in get_coordinates(geometry) for value in point)
    ):
        return specification.invalid_wkt_geometry, path
    minx, miny, maxx, maxy = (float(value) for value in geometry.bounds)
    return _Boundary((minx, miny, maxx, maxy), geometry)


def _count_geometry_coordinate_positions(geometry: BaseGeometry) -> int:
    from shapely.geometry import GeometryCollection, MultiPolygon, Polygon

    if isinstance(geometry, Polygon):
        return len(geometry.exterior.coords) + sum(
            len(interior.coords) for interior in geometry.interiors
        )
    if isinstance(geometry, MultiPolygon | GeometryCollection):
        return sum(_count_geometry_coordinate_positions(part) for part in geometry.geoms)
    return 0
