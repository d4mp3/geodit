"""Every Dataset Artifact adapter reads equivalent inputs into the same Dataset model.

The suite observes adapters at Dataset Artifact reading, not through Rules, and states
each expected model with the in-memory Dataset builder. Only unreadable values are
evaluated, because they fail when a Rule reads them rather than when they are read. An
adapter joins the suite by adding its writers for equivalent inputs and its misread hook
to `_ADAPTERS`; format quirks belong to per-adapter tests. A test-only adapter that
supplies nothing but the seam's obligations runs alongside the real ones.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal, cast

import numpy as np
import pytest
from numpy.typing import NDArray
from shapely import LineString, Point, Polygon, to_wkt

from geolint_core import ResourceBudget, TechnicalFailure, Verdict
from geolint_core._dataset import (
    _Dataset,
    _LogicalType,
    build_dataset,
    build_field,
    build_geometry_column,
    build_layer,
)
from geolint_core._dataset_artifact import ADAPTERS, read_dataset_artifact
from support.contracts import contract, rule
from support.dataset_artifacts import (
    Layer,
    geopackage,
    misread_field,
    shapefile_members,
    shapefile_zip,
    zip_archive,
)
from support.minimal_dataset_artifact import MINIMAL_ADAPTER, minimal_dataset_artifact, misread
from support.validation import evaluate
from support.workloads import WORKLOAD_AT_LIMITS, WORKLOAD_LAYERS


@dataclass(frozen=True)
class _Adapter:
    format: str
    # Creates `directory`, which does not exist yet, as `shapefile_zip` insists on doing.
    write: Callable[[Path, tuple[Layer, ...]], bytes]
    # Replaces stored bytes in every file the format keeps, before any packaging.
    write_edited: Callable[[Path, tuple[Layer, ...], bytes, bytes], bytes]
    # Makes the adapter's reading library hand back these values for one field. No stored
    # content yields a mistyped or unconvertible value, so only a misread can produce one.
    misread_field: Callable[[pytest.MonkeyPatch, str, NDArray[np.generic]], None]


def _write_geopackage(directory: Path, layers: tuple[Layer, ...]) -> bytes:
    directory.mkdir()
    return geopackage(directory / "dataset.gpkg", *layers)


def _write_edited_geopackage(
    directory: Path, layers: tuple[Layer, ...], old: bytes, new: bytes
) -> bytes:
    return _write_geopackage(directory, layers).replace(old, new)


def _write_edited_shapefile_zip(
    directory: Path, layers: tuple[Layer, ...], old: bytes, new: bytes
) -> bytes:
    members = shapefile_members(directory, *layers)
    return zip_archive({name: source.replace(old, new) for name, source in members.items()})


_ADAPTERS = (
    _Adapter("geopackage", _write_geopackage, _write_edited_geopackage, misread_field),
    _Adapter(
        "shapefile_zip",
        lambda directory, layers: shapefile_zip(directory, *layers),
        _write_edited_shapefile_zip,
        misread_field,
    ),
    _Adapter(
        "minimal",
        lambda _, layers: minimal_dataset_artifact(*layers),
        lambda _, layers, old, new: minimal_dataset_artifact(*layers).replace(old, new),
        misread,
    ),
)


@pytest.fixture(params=_ADAPTERS, ids=lambda adapter: adapter.format)
def adapter(request: pytest.FixtureRequest) -> _Adapter:
    return cast(_Adapter, request.param)


def _read(source: bytes, resource_budget: ResourceBudget | None = None) -> _Dataset:
    return read_dataset_artifact(
        source,
        ResourceBudget.phase01_local_v1() if resource_budget is None else resource_budget,
        adapters=(*ADAPTERS, MINIMAL_ADAPTER),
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
    source = adapter.write(tmp_path / "input", WORKLOAD_LAYERS)
    at_limits = replace(
        ResourceBudget.phase01_local_v1(), max_source_bytes=len(source), **WORKLOAD_AT_LIMITS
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
    ("limits", "workload"),
    [
        ({"max_layers": 1}, "layer"),
        ({"max_fields_per_layer": 1}, "fields per layer"),
        ({"max_features_per_layer": 1}, "features per layer"),
        ({"max_features_per_layer": 2, "max_total_features": 2}, "total features"),
    ],
)
def test_declared_counts_are_charged_before_any_data_is_materialised(
    adapter: _Adapter, tmp_path: Path, limits: dict[str, int], workload: str
) -> None:
    source = adapter.write(tmp_path / "input", (_OVER_DATA_LIMIT, _OVER_COUNT_LIMITS))
    data_limit = replace(ResourceBudget.phase01_local_v1(), max_variable_width_value_bytes=2)
    with pytest.raises(TechnicalFailure) as data_failure:
        _read(source, data_limit)
    assert (data_failure.value.code, data_failure.value.message) == _over_limit(
        "bytes per variable-width value"
    )

    with pytest.raises(TechnicalFailure) as failure:
        _read(source, replace(data_limit, **limits))

    assert (failure.value.code, failure.value.message) == _over_limit(workload)


_RECORDS = Layer(
    "records",
    {"code": ["a", "b"], "count": [1, 2]},
    [Point(0, 0), Point(1, 1)],
    geometry_type="Point",
)


def _records_contract(*, reading: str | None = None) -> bytes:
    rules = [rule("records_required", "required_layers", "{layers: [records]}")]
    if reading is not None:
        rules += [
            rule(
                "field_required", "required_columns", "{layer: records, columns: [" + reading + "]}"
            ),
            rule(
                "values_unique",
                "unique_values",
                "{layer: records, field: " + reading + ", null_policy: ignore}",
            ),
        ]
    return contract(*rules)


@pytest.mark.parametrize(
    ("field_name", "values"),
    [
        pytest.param("code", np.asarray([b"a", b"b"], dtype=object), id="mistyped"),
        pytest.param("count", np.asarray([1, "one"], dtype=object), id="unconvertible"),
    ],
)
def test_an_unreadable_value_fails_only_a_rule_that_reads_it(
    adapter: _Adapter,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    field_name: str,
    values: NDArray[np.generic],
) -> None:
    source = adapter.write(tmp_path / "input", (_RECORDS,))
    adapter.misread_field(monkeypatch, field_name, values)
    dataset = _read(source)

    assert evaluate(dataset, _records_contract()).verdict is Verdict.PASS
    with pytest.raises(TechnicalFailure) as failure:
        evaluate(dataset, _records_contract(reading=field_name))

    assert (failure.value.code, failure.value.message) == (
        "delivery_package_unreadable",
        "Delivery Package field value has an invalid source representation.",
    )


def test_text_its_declared_encoding_cannot_decode_is_unreadable(
    adapter: _Adapter, tmp_path: Path
) -> None:
    marker = b"undecodable"
    layer = replace(_RECORDS, fields={"code": [marker.decode(), "b"]})
    source = adapter.write_edited(tmp_path / "input", (layer,), marker, b"\xff" * len(marker))

    with pytest.raises(TechnicalFailure) as failure:
        _read(source)

    assert failure.value.code == "delivery_package_unreadable"


@pytest.mark.parametrize("understated", ["fields", "features"])
def test_a_layer_holding_more_than_it_declared_is_unreadable(
    understated: Literal["fields", "features"],
) -> None:
    # Only a test adapter can understate its counts; the meter charged what was declared.
    source = minimal_dataset_artifact(_RECORDS, understate=understated)

    with pytest.raises(TechnicalFailure) as failure:
        _read(source)

    assert (failure.value.code, failure.value.message) == (
        "delivery_package_unreadable",
        "Minimal Delivery Package could not be read completely.",
    )
