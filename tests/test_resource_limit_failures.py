"""Each resource limit fires at its own charging point, and the earliest one fires first.

The ladders lower every limit from one position onward by one, so the limit at that
position is the one a run reaches first; any reordering of charges changes the failure.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

import pyogrio
import pytest
from shapely.geometry import LineString

from geolint_core import ResourceBudget, TechnicalFailure, Verdict
from geolint_core._dataset import build_dataset, build_geometry_column, build_layer
from support.contracts import contract, rule
from support.dataset_artifacts import geopackage, shapefile_members, zip_archive
from support.validation import evaluate, validate
from support.workloads import WORKLOAD_AT_LIMITS, WORKLOAD_LAYERS

_READING_ORDER = (
    ("max_source_bytes", "source byte"),
    ("max_archive_entries", "archive entry"),
    ("max_expanded_archive_bytes", "expanded archive byte"),
    ("max_layers", "layer"),
    ("max_fields_per_layer", "fields per layer"),
    ("max_features_per_layer", "features per layer"),
    ("max_total_features", "total features"),
    # Each Layer's values are read before its geometries, and the first Layer before the
    # second, so per-item limits fire on the first Layer and totals only on the second.
    ("max_variable_width_value_bytes", "bytes per variable-width value"),
    ("max_coordinates_per_feature", "coordinates per feature"),
    ("max_total_variable_width_bytes", "total variable-width bytes"),
    ("max_total_coordinates", "total coordinates"),
)
_ARCHIVE_LIMITS = frozenset({"max_archive_entries", "max_expanded_archive_bytes"})


def _required_layers_contract(*layers: str) -> bytes:
    return contract(
        rule(
            "required_layers",
            "required_layers",
            f"{{layers: [{', '.join(layers)}]}}",
            suggested_action="Add the missing layer.",
        )
    )


def _workload(adapter: str, directory: Path) -> tuple[bytes, Mapping[str, int]]:
    if adapter == "geopackage":
        source = geopackage(directory / "workload.gpkg", *WORKLOAD_LAYERS)
        return source, {"max_source_bytes": len(source), **WORKLOAD_AT_LIMITS}
    members = shapefile_members(directory / "workload", *WORKLOAD_LAYERS)
    source = zip_archive(members)
    return source, {
        "max_source_bytes": len(source),
        "max_archive_entries": len(members),
        "max_expanded_archive_bytes": sum(map(len, members.values())),
        **WORKLOAD_AT_LIMITS,
    }


def _ladder(adapter: str) -> tuple[tuple[str, str], ...]:
    return tuple(
        step
        for step in _READING_ORDER
        if adapter == "shapefile_zip" or step[0] not in _ARCHIVE_LIMITS
    )


def _over(workload: str) -> tuple[str, str]:
    return (
        "validation_work_limit_exceeded",
        f"Delivery Package exceeds the configured {workload} limit.",
    )


@pytest.mark.parametrize(
    ("adapter", "position"),
    [
        *(("geopackage", position) for position in range(len(_ladder("geopackage")))),
        *(("shapefile_zip", position) for position in range(len(_ladder("shapefile_zip")))),
    ],
)
def test_the_earliest_exceeded_reading_limit_fails_the_run(
    tmp_path: Path, adapter: str, position: int
) -> None:
    source, at_limits = _workload(adapter, tmp_path)
    contract_bytes = _required_layers_contract("first", "second")
    exact = replace(ResourceBudget.phase01_local_v1(), **at_limits)
    assert validate(source, contract_bytes, resource_budget=exact).verdict is Verdict.PASS

    ladder = _ladder(adapter)
    lowered = {name: at_limits[name] - 1 for name, _ in ladder[position:]}
    with pytest.raises(TechnicalFailure) as failure:
        validate(source, contract_bytes, resource_budget=replace(exact, **lowered))

    assert (failure.value.code, failure.value.message) == _over(ladder[position][1])


@pytest.mark.parametrize("adapter", ["geopackage", "shapefile_zip"])
@pytest.mark.parametrize("declared", [-1, None])
def test_a_layer_that_declares_no_feature_count_is_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, adapter: str, declared: object
) -> None:
    # Neither OGR driver withholds the count today; the features limit is charged only
    # against the declared count, so a Layer without one must not be read unmetered.
    source, _ = _workload(adapter, tmp_path)
    read_info = pyogrio.read_info

    def without_feature_count(*args: object, **kwargs: object) -> dict[str, object]:
        return {**read_info(*args, **kwargs), "features": declared}

    monkeypatch.setattr(pyogrio, "read_info", without_feature_count)
    with pytest.raises(TechnicalFailure) as failure:
        validate(source, _required_layers_contract("first", "second"))

    assert failure.value.code == "delivery_package_unreadable"


_FINDING_LIMIT = (
    "validation_work_limit_exceeded",
    "Validation exceeds the configured Finding limit.",
)
_PAIR_LIMIT = (
    "validation_work_limit_exceeded",
    "Validation exceeds the configured spatial candidate-pair limit.",
)


def test_findings_are_charged_one_by_one_up_to_the_finding_limit(tmp_path: Path) -> None:
    source = geopackage(tmp_path / "workload.gpkg", *WORKLOAD_LAYERS)
    contract_bytes = _required_layers_contract("missing_a", "missing_b")
    exact = replace(ResourceBudget.phase01_local_v1(), max_findings=2)
    assert len(validate(source, contract_bytes, resource_budget=exact).findings) == 2

    with pytest.raises(TechnicalFailure) as failure:
        validate(source, contract_bytes, resource_budget=replace(exact, max_findings=1))

    assert (failure.value.code, failure.value.message) == _FINDING_LIMIT


def _far_endpoints() -> bytes:
    rules = [
        rule(
            rule_id,
            "endpoint_near_feature",
            f"{{line_layer: {line_layer}, target_layer: {target_layer}, max_distance_m: 1}}",
            suggested_action="Move endpoints near a target.",
        )
        for rule_id, line_layer, target_layer in (
            ("near", "lines", "targets"),
            ("reverse_near", "targets", "lines"),
        )
    ]
    for layer in ("lines", "targets"):
        rules.append(
            rule(
                f"{layer}_required",
                "required_layers",
                f"{{layers: [{layer}]}}",
                suggested_action="Add the layer.",
            )
        )
        for rule_type in ("crs_present", "crs_matches", "geometry_not_empty", "geometry_valid"):
            rules.append(
                rule(
                    f"{layer}_{rule_type}",
                    rule_type,
                    f"{{layer: {layer}}}",
                    suggested_action="Correct the feature.",
                )
            )
    return contract(*rules, contract_id="endpoint-check", expected_crs="EPSG:2180")


# Each Rule queries two endpoints 10 m from the only line in the other Layer: two
# candidate pairs and two Findings per Rule.
_FAR_ENDPOINTS = build_dataset(
    build_layer(
        "lines",
        geometry=build_geometry_column([LineString([(0, 0), (10, 0)])], crs="EPSG:2180"),
    ),
    build_layer(
        "targets",
        geometry=build_geometry_column([LineString([(0, 10), (10, 10)])], crs="EPSG:2180"),
    ),
)


@pytest.mark.parametrize(
    ("lowered", "expected"),
    [
        ({"max_spatial_candidate_pairs_per_rule": 1}, _PAIR_LIMIT),
        ({"max_total_spatial_candidate_pairs": 3}, _PAIR_LIMIT),
        ({"max_findings": 3}, _FINDING_LIMIT),
        # A batch's candidate pairs are charged before any of its Findings.
        ({"max_spatial_candidate_pairs_per_rule": 1, "max_findings": 1}, _PAIR_LIMIT),
    ],
)
def test_spatial_candidate_pairs_are_charged_per_rule_and_in_total(
    lowered: dict[str, int], expected: tuple[str, str]
) -> None:
    exact = replace(
        ResourceBudget.phase01_local_v1(),
        max_spatial_candidate_pairs_per_rule=2,
        max_total_spatial_candidate_pairs=4,
        max_findings=4,
    )
    assert len(evaluate(_FAR_ENDPOINTS, _far_endpoints(), resource_budget=exact).findings) == 4

    with pytest.raises(TechnicalFailure) as failure:
        evaluate(_FAR_ENDPOINTS, _far_endpoints(), resource_budget=replace(exact, **lowered))

    assert (failure.value.code, failure.value.message) == expected
