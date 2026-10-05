from __future__ import annotations

from datetime import date, datetime, time
from uuid import UUID

import pytest
from shapely import Point

from geolint_core._dataset import (
    _CrsStatus,
    _LogicalType,
    build_dataset,
    build_field,
    build_geometry_column,
    build_layer,
)


def test_geometries_must_cover_every_feature() -> None:
    with pytest.raises(ValueError, match="every feature"):
        build_layer(
            "points",
            geometry=build_geometry_column([Point(0, 0)], crs="EPSG:2180"),
            feature_count=2,
        )


def test_field_values_must_cover_every_feature() -> None:
    with pytest.raises(ValueError, match="every feature"):
        build_layer(
            "records",
            fields=[
                build_field("code", _LogicalType.STRING, ["a", "b"]),
                build_field("count", _LogicalType.INTEGER, [1]),
            ],
        )


def test_layer_names_must_be_unambiguous() -> None:
    with pytest.raises(ValueError, match="ambiguous"):
        build_dataset(build_layer("Points"), build_layer("points"))


def test_field_names_must_be_unambiguous() -> None:
    with pytest.raises(ValueError, match="ambiguous"):
        build_layer(
            "records",
            fields=[
                build_field("Code", _LogicalType.STRING, ["a"]),
                build_field("code", _LogicalType.STRING, ["b"]),
            ],
        )


@pytest.mark.parametrize(
    ("logical_type", "value"),
    [
        (_LogicalType.BOOLEAN, 1),
        (_LogicalType.INTEGER, True),
        (_LogicalType.INTEGER, "1"),
        (_LogicalType.REAL, 1),
        # Every adapter reads a stored NaN real as a null.
        (_LogicalType.REAL, float("nan")),
        (_LogicalType.STRING, b"a"),
        (_LogicalType.JSON, {"a": 1}),
        (_LogicalType.UUID, UUID(int=1)),
        (_LogicalType.DATE, date(2026, 1, 2)),
        (_LogicalType.TIME, time(3, 4, 5)),
        (_LogicalType.DATETIME, datetime(2026, 1, 2, 3, 4, 5)),
        (_LogicalType.BINARY, "00ff"),
    ],
)
def test_values_must_be_canonical_for_their_logical_type(
    logical_type: _LogicalType, value: object
) -> None:
    with pytest.raises(ValueError, match="canonical"):
        build_field("value", logical_type, [value])  # type: ignore[list-item]


@pytest.mark.parametrize(
    ("crs", "crs_status"),
    [(None, _CrsStatus.USABLE), ("EPSG:2180", _CrsStatus.MISSING)],
)
def test_crs_status_must_agree_with_the_crs(crs: str | None, crs_status: _CrsStatus) -> None:
    with pytest.raises(ValueError, match="CRS status"):
        build_geometry_column([Point(0, 0)], crs=crs, crs_status=crs_status)


def test_geometries_must_be_decoded_geometries() -> None:
    with pytest.raises(ValueError, match="geometry"):
        build_geometry_column([b"\x01\x01\x00\x00\x00"], crs="EPSG:2180")


def test_a_layer_needs_a_name() -> None:
    with pytest.raises(ValueError, match="name"):
        build_layer("")


def test_a_layer_cannot_have_a_negative_feature_count() -> None:
    with pytest.raises(ValueError, match="feature count"):
        build_layer("records", feature_count=-1)
