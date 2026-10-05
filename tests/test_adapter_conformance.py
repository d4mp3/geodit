"""Every Dataset Artifact adapter reads equivalent inputs into the same Dataset model.

The suite observes adapters at Dataset Artifact reading, not through Rules, and states
each expected model with the in-memory Dataset builder. An adapter joins it by adding a
writer for equivalent inputs to `_ADAPTERS`; format quirks belong to per-adapter tests.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import cast

import numpy as np
import pytest
from shapely import LineString, Point, Polygon, to_wkt

from geolint_core import ResourceBudget, TechnicalFailure
from geolint_core._dataset import (
    _Dataset,
    _LogicalType,
    build_dataset,
    build_field,
    build_geometry_column,
    build_layer,
)
from geolint_core._dataset_artifact import read_dataset_artifact
from support.dataset_artifacts import Layer, geopackage, shapefile_zip


@dataclass(frozen=True)
class _Adapter:
    format: str
    # Creates `directory`, which does not exist yet, as `shapefile_zip` insists on doing.
    write: Callable[[Path, tuple[Layer, ...]], bytes]


def _write_geopackage(directory: Path, layers: tuple[Layer, ...]) -> bytes:
    directory.mkdir()
    return geopackage(directory / "dataset.gpkg", *layers)


_ADAPTERS = (
    _Adapter("geopackage", _write_geopackage),
    _Adapter("shapefile_zip", lambda directory, layers: shapefile_zip(directory, *layers)),
)


@pytest.fixture(params=_ADAPTERS, ids=lambda adapter: adapter.format)
def adapter(request: pytest.FixtureRequest) -> _Adapter:
    return cast(_Adapter, request.param)


def _read(source: bytes, resource_budget: ResourceBudget | None = None) -> _Dataset:
    return read_dataset_artifact(
        source,
        ResourceBudget.phase01_local_v1() if resource_budget is None else resource_budget,
    )


def _logical_model(dataset: _Dataset) -> list[dict[str, object]]:
    # Source types name each format's own storage, so only the logical model is shared.
    return [
        {
            "layer": layer.name,
            "feature_count": layer.feature_count,
            "fields": [
                (
                    field.name,
                    field.logical_type,
                    field.nulls.tolist(),
                    None
                    if field.logical_type is None
                    else [
                        None if field.is_null(index) else field.value(index)
                        for index in range(layer.feature_count)
                    ],
                )
                for field in layer.fields.values()
            ],
            "geometry": None
            if layer.geometry is None
            else (
                layer.geometry.crs_status,
                # Unrounded, so any coordinate difference shows.
                [
                    None if geometry is None else to_wkt(geometry, rounding_precision=-1)
                    for geometry in layer.geometry.geometries
                ],
                layer.geometry.states,
            ),
        }
        for layer in dataset.layers
    ]


# Every adapter can store these exactly. A Shapefile reads an empty string or an empty
# geometry as a null and rewrites ring orientation, so no value here is empty and no
# ring is counter-clockwise.
_EQUIVALENT_INPUT = (
    Layer(
        "lines",
        {
            "code": ["a", None, "ż"],
            "count": [1, None, -4],
            "ratio": [0.5, None, -1.25],
            "flag": [True, None, False],
            "day": np.ma.masked_array(
                np.asarray(["2026-01-02", "2026-01-02", "2026-12-31"], dtype="datetime64[D]"),
                mask=[False, True, False],
            ),
        },
        [LineString([(0, 0), (1, 1)]), None, LineString([(2, 2), (3, 3), (4, 5)])],
        geometry_type="LineString",
    ),
    Layer(
        "points",
        {"id": [1, 2]},
        [Point(1, 2, 3), Point(4, 5, 6)],
        geometry_type="Point Z",
        crs=None,
    ),
    Layer(
        "zones",
        {"id": [1, 2]},
        [
            Polygon([(0, 0), (0, 1), (1, 1), (1, 0), (0, 0)]),
            Polygon([(0, 0), (2, 2), (2, 0), (0, 2), (0, 0)]),
        ],
        geometry_type="Polygon",
    ),
)
_EXPECTED_MODEL = build_dataset(
    build_layer(
        "lines",
        fields=[
            build_field("code", _LogicalType.STRING, ["a", None, "ż"]),
            build_field("count", _LogicalType.INTEGER, [1, None, -4]),
            build_field("ratio", _LogicalType.REAL, [0.5, None, -1.25]),
            build_field("flag", _LogicalType.BOOLEAN, [True, None, False]),
            build_field("day", _LogicalType.DATE, ["2026-01-02", None, "2026-12-31"]),
        ],
        geometry=build_geometry_column(
            [LineString([(0, 0), (1, 1)]), None, LineString([(2, 2), (3, 3), (4, 5)])],
            crs="EPSG:2180",
        ),
    ),
    build_layer(
        "points",
        fields=[build_field("id", _LogicalType.INTEGER, [1, 2])],
        geometry=build_geometry_column([Point(1, 2, 3), Point(4, 5, 6)], crs=None),
    ),
    build_layer(
        "zones",
        fields=[build_field("id", _LogicalType.INTEGER, [1, 2])],
        geometry=build_geometry_column(
            [
                Polygon([(0, 0), (0, 1), (1, 1), (1, 0), (0, 0)]),
                Polygon([(0, 0), (2, 2), (2, 0), (0, 2), (0, 0)]),
            ],
            crs="EPSG:2180",
        ),
    ),
)


def test_equivalent_inputs_read_into_the_same_dataset_model(
    adapter: _Adapter, tmp_path: Path
) -> None:
    dataset = _read(adapter.write(tmp_path / "input", _EQUIVALENT_INPUT))

    assert dataset.format == adapter.format
    assert _logical_model(dataset) == _logical_model(_EXPECTED_MODEL)


def _workload_layer(name: str) -> Layer:
    return Layer(
        name,
        {"name": ["é", "é"], "sequence": [1, 2]},
        [LineString([(0, 0), (1, 1), (2, 2)]), LineString([(3, 3), (4, 4), (5, 5)])],
        geometry_type="LineString",
    )


_WORKLOAD = (_workload_layer("first"), _workload_layer("second"))
# Exactly the workload of `_WORKLOAD`; "é" is two UTF-8 bytes.
_WORKLOAD_AT_LIMITS = {
    "max_layers": 2,
    "max_fields_per_layer": 2,
    "max_features_per_layer": 2,
    "max_total_features": 4,
    "max_coordinates_per_feature": 3,
    "max_total_coordinates": 12,
    "max_variable_width_value_bytes": 2,
    "max_total_variable_width_bytes": 8,
}


def _over_limit(workload: str) -> tuple[str, str]:
    return (
        "validation_work_limit_exceeded",
        f"Delivery Package exceeds the configured {workload} limit.",
    )


@pytest.mark.parametrize(
    ("limit", "workload"),
    [
        ("max_source_bytes", "source byte"),
        ("max_layers", "layer"),
        ("max_fields_per_layer", "fields per layer"),
        ("max_features_per_layer", "features per layer"),
        ("max_total_features", "total features"),
        ("max_coordinates_per_feature", "coordinates per feature"),
        ("max_total_coordinates", "total coordinates"),
        ("max_variable_width_value_bytes", "bytes per variable-width value"),
        ("max_total_variable_width_bytes", "total variable-width bytes"),
    ],
)
def test_a_dataset_artifact_over_a_resource_limit_fails_on_that_limit(
    adapter: _Adapter, tmp_path: Path, limit: str, workload: str
) -> None:
    source = adapter.write(tmp_path / "input", _WORKLOAD)
    at_limits = replace(
        ResourceBudget.phase01_local_v1(), max_source_bytes=len(source), **_WORKLOAD_AT_LIMITS
    )
    _read(source, at_limits)

    with pytest.raises(TechnicalFailure) as failure:
        _read(source, replace(at_limits, **{limit: getattr(at_limits, limit) - 1}))

    assert (failure.value.code, failure.value.message) == _over_limit(workload)


@pytest.mark.parametrize(
    "truncated",
    [
        pytest.param(lambda source: source[: len(source) // 2], id="halfway"),
        pytest.param(lambda source: source[:-1], id="last byte"),
    ],
)
def test_a_truncated_dataset_artifact_is_unreadable(
    adapter: _Adapter, tmp_path: Path, truncated: Callable[[bytes], bytes]
) -> None:
    source = adapter.write(tmp_path / "input", _EQUIVALENT_INPUT)

    with pytest.raises(TechnicalFailure) as failure:
        _read(truncated(source))

    assert failure.value.code == "delivery_package_unreadable"


# Every adapter reads "a" before "b", so an adapter that charged each Layer's counts only
# when reading it would fail on the data of "a" first.
_OVER_DATA_LIMIT = Layer("a", {"text": ["abc"]}, [Point(0, 0)], geometry_type="Point")
_OVER_COUNT_LIMITS = Layer(
    "b", {"one": [1, 2], "two": [1, 2]}, [Point(0, 0), Point(1, 1)], geometry_type="Point"
)


@pytest.mark.parametrize(
    ("limit", "value", "workload"),
    [
        ("max_layers", 1, "layer"),
        ("max_fields_per_layer", 1, "fields per layer"),
        ("max_features_per_layer", 1, "features per layer"),
        ("max_total_features", 2, "total features"),
    ],
)
def test_declared_counts_are_charged_before_any_data_is_materialised(
    adapter: _Adapter, tmp_path: Path, limit: str, value: int, workload: str
) -> None:
    source = adapter.write(tmp_path / "input", (_OVER_DATA_LIMIT, _OVER_COUNT_LIMITS))
    data_limit = replace(ResourceBudget.phase01_local_v1(), max_variable_width_value_bytes=2)
    with pytest.raises(TechnicalFailure) as data_failure:
        _read(source, data_limit)
    assert (data_failure.value.code, data_failure.value.message) == _over_limit(
        "bytes per variable-width value"
    )

    with pytest.raises(TechnicalFailure) as failure:
        _read(source, replace(data_limit, **{limit: value}))

    assert (failure.value.code, failure.value.message) == _over_limit(workload)
