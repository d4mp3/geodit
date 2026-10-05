from __future__ import annotations

import json
from dataclasses import replace
from math import copysign
from pathlib import Path
from typing import cast

import numpy as np
import pytest
from click.testing import CliRunner
from shapely.geometry import LineString, MultiLineString, Point, Polygon
from shapely.geometry.base import BaseGeometry

from geolint_cli.main import click_cli as cli
from geolint_core import (
    ContractValidationError,
    ResourceBudget,
    TechnicalFailure,
    serialize_validation_result_json,
)
from support.contracts import contract, rule
from support.dataset_artifacts import Layer, geopackage
from support.validation import validate_through_core_and_cli


def _layer(name: str, geometries: list[BaseGeometry | None], *, crs: str = "EPSG:2180") -> Layer:
    return Layer(
        name, {"sequence": np.arange(len(geometries), dtype=np.int64)}, geometries, crs=crs
    )


def _contract(
    max_distance_m: float = 5,
    *,
    reverse_rule: bool = False,
    expected_crs: str = "EPSG:2180",
) -> bytes:
    action = "Move endpoints near a target."
    rules = [
        rule(
            "near",
            "endpoint_near_feature",
            f"{{line_layer: lines, target_layer: targets, max_distance_m: {max_distance_m}}}",
            suggested_action=action,
        )
    ]
    if reverse_rule:
        rules.append(
            rule(
                "reverse_near",
                "endpoint_near_feature",
                "{line_layer: targets, target_layer: lines, max_distance_m: 5}",
                suggested_action=action,
            )
        )
    for layer in ("lines", "targets"):
        for rule_type in ("crs_present", "crs_matches", "geometry_not_empty", "geometry_valid"):
            rules.append(
                rule(
                    f"{layer}_{rule_type}",
                    rule_type,
                    f"{{layer: {layer}}}",
                    suggested_action="Correct the feature.",
                )
            )
        rules.append(
            rule(
                f"{layer}_required",
                "required_layers",
                f"{{layers: [{layer}]}}",
                suggested_action="Add the layer.",
            )
        )
    return contract(*rules, contract_id="endpoint-check", expected_crs=expected_crs)


def test_endpoint_threshold_equality_passes_and_nearest_target_uses_full_geometry(
    tmp_path: Path,
) -> None:
    package = geopackage(
        tmp_path / "delivery.gpkg",
        _layer("lines", [LineString([(0, 0), (10, 0)])]),
        _layer("targets", [LineString([(0, 5), (0, 20)]), Point(10, 5)]),
        spatial_index=False,
    )

    result = validate_through_core_and_cli(package, _contract())

    assert result.verdict == "pass"
    assert result.findings == ()


def test_merged_multiline_uses_sorted_distinct_outer_endpoints(tmp_path: Path) -> None:
    package = geopackage(
        tmp_path / "chains.gpkg",
        _layer("lines", [MultiLineString([[(10, 0), (5, 0)], [(0, 0), (5, 0)], [(5, 0), (5, 5)]])]),
        _layer("targets", [Point(100, 100)]),
        spatial_index=False,
    )

    result = validate_through_core_and_cli(package, _contract())

    assert sorted(
        cast(tuple[float, float], finding.details["endpoint"]) for finding in result.findings
    ) == [
        (0.0, 0.0),
        (5.0, 5.0),
        (10.0, 0.0),
    ]
    assert all(
        finding.diagnostic_geometry == {"type": "Point", "coordinates": finding.details["endpoint"]}
        for finding in result.findings
    )


def test_negative_zero_is_normalized_in_completed_result(tmp_path: Path) -> None:
    package = geopackage(
        tmp_path / "negative-zero.gpkg",
        _layer("lines", [LineString([(-0.0, -0.0), (10, 0)])]),
        _layer("targets", [Point(100, 100)]),
        spatial_index=False,
    )

    result = validate_through_core_and_cli(package, _contract())

    first = next(finding for finding in result.findings if finding.details["endpoint"] == (0, 0))
    assert first.details["endpoint"] == (0.0, 0.0)
    assert first.diagnostic_geometry is not None
    assert first.diagnostic_geometry["coordinates"] == (0.0, 0.0)
    assert all(copysign(1.0, value) == 1.0 for value in first.details["endpoint"])
    assert all(copysign(1.0, value) == 1.0 for value in first.diagnostic_geometry["coordinates"])


def test_same_feature_findings_use_canonical_details_tie_breaker(tmp_path: Path) -> None:
    package = geopackage(
        tmp_path / "detail-order.gpkg",
        _layer("lines", [LineString([(0, 0), (10, 0)])]),
        _layer("targets", [Point(0, 9)]),
        spatial_index=False,
    )

    result = validate_through_core_and_cli(package, _contract())
    near_findings = [finding for finding in result.findings if finding.rule_id == "near"]

    assert [(finding.finding_id, finding.details["endpoint"]) for finding in near_findings] == [
        ("F000001", (10.0, 0.0)),
        ("F000002", (0.0, 0.0)),
    ]


def test_details_tie_breaker_uses_canonical_binary64_spelling(tmp_path: Path) -> None:
    package = geopackage(
        tmp_path / "number-order.gpkg",
        _layer("lines", [LineString([(0.000001, 0), (0.9, 0)])]),
        _layer("targets", [Point(0, 0)]),
        spatial_index=False,
    )

    contract_bytes = _contract(max_distance_m=0.0000001).replace(
        b"max_distance_m: 1e-07", b"max_distance_m: 0.0000001"
    )
    result = validate_through_core_and_cli(package, contract_bytes)
    near_findings = [finding for finding in result.findings if finding.rule_id == "near"]

    assert [(finding.finding_id, finding.details["endpoint"]) for finding in near_findings] == [
        ("F000001", (0.000001, 0.0)),
        ("F000002", (0.9, 0.0)),
    ]


def test_exact_nearest_tie_uses_smallest_target_feature_index(tmp_path: Path) -> None:
    package = geopackage(
        tmp_path / "ties.gpkg",
        _layer("lines", [LineString([(0, 0), (10, 0)])]),
        _layer("targets", [Point(0, 6), Point(0, -6)]),
        spatial_index=False,
    )

    result = validate_through_core_and_cli(package, _contract())

    assert len(result.findings) == 2
    near_endpoint = next(
        finding for finding in result.findings if finding.details["endpoint"] == (0, 0)
    )
    assert near_endpoint.details["nearest_target_feature_ref"] == {"index": 0}
    assert near_endpoint.details["distance_m"] == 6.0


def test_projected_foot_units_are_converted_to_metres(tmp_path: Path) -> None:
    package = geopackage(
        tmp_path / "feet.gpkg",
        _layer("lines", [LineString([(0, 0), (20, 0)])], crs="EPSG:2277"),
        _layer("targets", [Point(0, 10), Point(20, 10)], crs="EPSG:2277"),
        spatial_index=False,
    )

    passing = validate_through_core_and_cli(package, _contract(3.1, expected_crs="EPSG:2277"))
    failing = validate_through_core_and_cli(package, _contract(3.0, expected_crs="EPSG:2277"))

    assert passing.findings == ()
    assert len(failing.findings) == 2
    assert all(
        abs(cast(float, finding.details["distance_m"]) - 3.0480060960121925) < 1e-12
        for finding in failing.findings
    )


def test_exact_metre_threshold_in_projected_foot_crs_passes(tmp_path: Path) -> None:
    package = geopackage(
        tmp_path / "foot-equality.gpkg",
        _layer("lines", [LineString([(0, 0), (20, 0)])], crs="EPSG:2277"),
        _layer("targets", [Point(0, 7), Point(20, 7)], crs="EPSG:2277"),
        spatial_index=False,
    )

    result = validate_through_core_and_cli(
        package, _contract(2.1336042672085345, expected_crs="EPSG:2277")
    )

    assert result.findings == ()


def test_missing_targets_and_nonlinear_or_closed_lines_have_nullable_diagnostics(
    tmp_path: Path,
) -> None:
    package = geopackage(
        tmp_path / "unmatched.gpkg",
        _layer(
            "lines",
            [
                LineString([(0, 0), (10, 0)]),
                Polygon([(0, 0), (1, 0), (1, 1), (0, 0)]),
                LineString([(0, 0), (1, 0), (0, 0)]),
            ],
        ),
        _layer("targets", [None]),
        spatial_index=False,
    )

    result = validate_through_core_and_cli(package, _contract())

    endpoint_findings = [finding for finding in result.findings if "endpoint" in finding.details]
    other_findings = [
        finding
        for finding in result.findings
        if finding.rule_id == "near" and "reason" in finding.details
    ]
    assert len(endpoint_findings) == 2
    assert all(
        finding.details["nearest_target_feature_ref"] is None for finding in endpoint_findings
    )
    assert all(finding.details["distance_m"] is None for finding in endpoint_findings)
    assert [finding.details["reason"] for finding in other_findings] == [
        "nonlinear_geometry",
        "closed_line",
    ]
    assert all(finding.diagnostic_geometry is None for finding in other_findings)


def test_invalid_target_is_excluded_while_valid_peer_is_considered(tmp_path: Path) -> None:
    package = geopackage(
        tmp_path / "eligible-targets.gpkg",
        _layer("lines", [LineString([(0, 0), (10, 0)])]),
        _layer(
            "targets",
            [
                Polygon([(0, 0), (10, 10), (10, 0), (0, 10), (0, 0)]),
                Point(0, 6),
            ],
        ),
        spatial_index=False,
    )

    result = validate_through_core_and_cli(package, _contract())

    near_findings = [finding for finding in result.findings if finding.rule_id == "near"]
    assert len(near_findings) == 2
    assert near_findings[0].details["nearest_target_feature_ref"] == {"index": 1}
    assert any(finding.rule_id == "targets_geometry_valid" for finding in result.findings)
    assert result.rule_outcomes[0].status == "completed"


def test_geographic_expected_crs_rejects_endpoint_contract_before_ingestion() -> None:
    contract_bytes = _contract().replace(b"EPSG:2180", b"EPSG:4326")

    with pytest.raises(ContractValidationError) as error:
        validate_through_core_and_cli(b"unsupported package", contract_bytes)

    diagnostics = cast(list[dict[str, object]], error.value.details["diagnostics"])
    assert any(diagnostic["code"] == "invalid_endpoint_crs" for diagnostic in diagnostics)


def test_candidate_pair_limits_accept_equality_and_fail_atomically(tmp_path: Path) -> None:
    package = geopackage(
        tmp_path / "candidate-limits.gpkg",
        _layer("lines", [LineString([(0, 0), (10, 0)])]),
        _layer("targets", [Point(0, 6), Point(0, -6)]),
        spatial_index=False,
    )
    budget = replace(
        ResourceBudget.phase01_local_v1(),
        max_spatial_candidate_pairs_per_rule=4,
        max_total_spatial_candidate_pairs=4,
    )
    assert (
        len(validate_through_core_and_cli(package, _contract(), resource_budget=budget).findings)
        == 2
    )

    with pytest.raises(TechnicalFailure) as error:
        validate_through_core_and_cli(
            package,
            _contract(),
            resource_budget=replace(budget, max_spatial_candidate_pairs_per_rule=3),
        )
    assert error.value.code == "validation_work_limit_exceeded"

    with pytest.raises(TechnicalFailure) as error:
        validate_through_core_and_cli(
            package,
            _contract(),
            resource_budget=replace(budget, max_total_spatial_candidate_pairs=3),
        )
    assert error.value.code == "validation_work_limit_exceeded"


def test_total_candidate_limit_accumulates_across_rules(tmp_path: Path) -> None:
    package = geopackage(
        tmp_path / "two-rules.gpkg",
        _layer("lines", [LineString([(0, 0), (10, 0)])]),
        _layer("targets", [LineString([(0, 10), (10, 10)])]),
        spatial_index=False,
    )
    budget = replace(
        ResourceBudget.phase01_local_v1(),
        max_spatial_candidate_pairs_per_rule=2,
        max_total_spatial_candidate_pairs=4,
    )

    result = validate_through_core_and_cli(
        package, _contract(reverse_rule=True), resource_budget=budget
    )
    assert [finding.rule_id for finding in result.findings] == [
        "near",
        "near",
        "reverse_near",
        "reverse_near",
    ]

    with pytest.raises(TechnicalFailure) as error:
        validate_through_core_and_cli(
            package,
            _contract(reverse_rule=True),
            resource_budget=replace(budget, max_total_spatial_candidate_pairs=3),
        )
    assert error.value.code == "validation_work_limit_exceeded"


def test_endpoint_batches_preserve_sorted_findings_and_exact_pair_count(tmp_path: Path) -> None:
    lines = [LineString([(position * 10, 0), (position * 10 + 1, 0)]) for position in range(40)]
    package = geopackage(
        tmp_path / "many-endpoints.gpkg",
        _layer("lines", lines),
        _layer("targets", [Point(-100, 0), Point(-101, 0)]),
        spatial_index=False,
    )
    budget = replace(
        ResourceBudget.phase01_local_v1(),
        max_spatial_candidate_pairs_per_rule=80,
        max_total_spatial_candidate_pairs=80,
    )

    result = validate_through_core_and_cli(package, _contract(), resource_budget=budget)

    assert len(result.findings) == 80
    assert result.findings[0].details["endpoint"] == (0.0, 0.0)
    assert result.findings[-1].details["endpoint"] == (391.0, 0.0)
    unbatched_result = validate_through_core_and_cli(package, _contract())
    assert result == unbatched_result
    assert serialize_validation_result_json(result) == serialize_validation_result_json(
        unbatched_result
    )

    with pytest.raises(TechnicalFailure) as error:
        validate_through_core_and_cli(
            package,
            _contract(),
            resource_budget=replace(budget, max_spatial_candidate_pairs_per_rule=79),
        )
    assert error.value.code == "validation_work_limit_exceeded"


def test_cli_reports_endpoint_findings_from_real_package(tmp_path: Path) -> None:
    package_path = tmp_path / "delivery.gpkg"
    contract_path = tmp_path / "contract.yml"
    geopackage(
        package_path,
        _layer("lines", [LineString([(0, 0), (10, 0)])]),
        _layer("targets", [Point(0, 6)]),
        spatial_index=False,
    )
    contract_path.write_bytes(_contract())

    response = CliRunner().invoke(
        cli, ["validate", str(package_path), "--contract", str(contract_path)]
    )

    assert response.exit_code == 1
    document = json.loads(response.stdout_bytes)
    assert document["verdict"] == "fail"
    assert [finding["rule_id"] for finding in document["findings"]] == ["near", "near"]
