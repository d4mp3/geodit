from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import numpy as np
import pytest
from click.testing import CliRunner
from shapely.geometry import LineString, Point, Polygon
from shapely.geometry.base import BaseGeometry

from geolint_cli.main import click_cli as cli
from geolint_core import ContractValidationError, RuleOutcomeStatus, Verdict
from support.contracts import contract, rule
from support.dataset_artifacts import Layer, geopackage
from support.validation import validate_through_core_and_cli


def _features(geometries: list[BaseGeometry | None], *, crs: str = "EPSG:2180") -> Layer:
    return Layer(
        "features",
        {"sequence": np.arange(len(geometries), dtype=np.int64)},
        geometries,
        crs=crs,
    )


def _contract(boundary: str, *, range_severity: str = "error") -> bytes:
    return contract(
        rule(
            "within_boundary",
            "within_boundary",
            "{layer: features}",
            suggested_action="Move the feature inside the Boundary.",
        ),
        rule(
            "coordinate_range",
            "coordinate_range",
            "{layer: features}",
            severity=range_severity,
            suggested_action="Correct the feature coordinates.",
        ),
        rule(
            "geometry_valid",
            "geometry_valid",
            "{layer: features}",
            suggested_action="Repair invalid geometry.",
        ),
        rule(
            "geometry_not_empty",
            "geometry_not_empty",
            "{layer: features}",
            suggested_action="Add geometry.",
        ),
        rule(
            "crs_matches",
            "crs_matches",
            "{layer: features}",
            suggested_action="Use the expected CRS.",
        ),
        rule("crs_present", "crs_present", "{layer: features}", suggested_action="Set a CRS."),
        rule(
            "features_required",
            "required_layers",
            "{layers: [features]}",
            suggested_action="Add features.",
        ),
        contract_id="boundary-check",
        boundary=boundary,
    )


def test_coordinate_range_checks_every_vertex_once_per_feature_and_preserves_peers(
    tmp_path: Path,
) -> None:
    package = geopackage(
        tmp_path / "lines.gpkg",
        _features([LineString([(1, 1), (11, 5), (-1, 5), (2, 2)]), Point(10, 10)]),
        spatial_index=False,
    )

    result = validate_through_core_and_cli(package, _contract("{bbox: [0, 0, 10, 10]}"))

    assert result.verdict is Verdict.FAIL
    assert [(finding.rule_id, finding.target["feature_ref"]) for finding in result.findings] == [
        ("coordinate_range", {"index": 0})
    ]
    assert result.rule_outcomes[0].status is RuleOutcomeStatus.COMPLETED
    assert result.rule_outcomes[1].finding_count == 1
    assert result.findings[0].diagnostic_geometry == {
        "type": "Point",
        "coordinates": (11.0, 5.0),
    }


def test_wkt_hole_and_escape_fail_coverage_while_boundary_contact_passes(
    tmp_path: Path,
) -> None:
    package = geopackage(
        tmp_path / "shapes.gpkg",
        _features(
            [
                LineString([(1, 5), (9, 5)]),
                Polygon([(3, 3), (7, 3), (7, 7), (3, 7), (3, 3)]),
                LineString([(0, 0), (10, 0)]),
                Point(11, 5),
            ]
        ),
        spatial_index=False,
    )
    boundary = "'POLYGON ((0 0, 10 0, 10 10, 0 10, 0 0), (4 4, 6 4, 6 6, 4 6, 4 4))'"

    result = validate_through_core_and_cli(package, _contract(f"{{wkt: {boundary}}}"))

    assert [(finding.rule_id, finding.target["feature_ref"]) for finding in result.findings] == [
        ("within_boundary", {"index": 0}),
        ("within_boundary", {"index": 1}),
        ("coordinate_range", {"index": 3}),
    ]
    assert all(finding.diagnostic_geometry is not None for finding in result.findings)


def test_bbox_and_rectangular_wkt_have_equivalent_spatial_results(tmp_path: Path) -> None:
    package = geopackage(
        tmp_path / "rectangle.gpkg",
        _features([Point(0, 5), Point(5, 5), LineString([(5, 5), (12, 5)])]),
        spatial_index=False,
    )
    bbox = validate_through_core_and_cli(package, _contract("{bbox: [0, 0, 10, 10]}"))
    wkt = validate_through_core_and_cli(
        package, _contract("{wkt: 'POLYGON ((0 0, 10 0, 10 10, 0 10, 0 0))'}")
    )

    assert [(finding.rule_id, finding.target, finding.details) for finding in bbox.findings] == [
        (finding.rule_id, finding.target, finding.details) for finding in wkt.findings
    ]
    assert bbox.rule_outcomes == wkt.rule_outcomes


def test_cli_evaluates_spatial_rules_with_real_package(tmp_path: Path) -> None:
    package_path = tmp_path / "delivery.gpkg"
    contract_path = tmp_path / "contract.yml"
    geopackage(
        package_path, _features([LineString([(1, 1), (11, 1)]), Point(5, 5)]), spatial_index=False
    )
    contract_path.write_bytes(_contract("{bbox: [0, 0, 10, 10]}"))

    response = CliRunner().invoke(
        cli, ["validate", str(package_path), "--contract", str(contract_path)]
    )

    document = json.loads(response.stdout_bytes)
    assert response.exit_code == 1
    assert document["verdict"] == "fail"
    assert [
        (finding["rule_id"], finding["target"]["feature_ref"]) for finding in document["findings"]
    ] == [("coordinate_range", {"index": 0})]


def test_non_blocking_range_finding_does_not_mask_boundary_containment(tmp_path: Path) -> None:
    package = geopackage(
        tmp_path / "warnings.gpkg",
        _features([None, Point(11, 5), Point(5, 5)]),
        spatial_index=False,
    )

    result = validate_through_core_and_cli(
        package, _contract("{bbox: [0, 0, 10, 10]}", range_severity="warning")
    )

    assert [(finding.rule_id, finding.target["feature_ref"]) for finding in result.findings] == [
        ("within_boundary", {"index": 1}),
        ("coordinate_range", {"index": 1}),
        ("geometry_not_empty", {"index": 0}),
    ]
    assert result.rule_outcomes[0].status is RuleOutcomeStatus.COMPLETED
    assert result.rule_outcomes[1].status is RuleOutcomeStatus.COMPLETED


@pytest.mark.parametrize(
    "boundary",
    [
        "{wkt: 'POLYGON Z ((0 0 1, 10 0 1, 10 10 1, 0 0 1))'}",
        "{wkt: 'POLYGON ((0 0, 10 10, 10 0, 0 10, 0 0))'}",
        "{wkt: 'POLYGON EMPTY'}",
    ],
)
def test_invalid_wkt_boundary_is_a_contract_failure(tmp_path: Path, boundary: str) -> None:
    package = geopackage(tmp_path / "valid.gpkg", _features([Point(5, 5)]), spatial_index=False)

    with pytest.raises(ContractValidationError) as error:
        validate_through_core_and_cli(package, _contract(boundary))

    diagnostics = cast(list[dict[str, object]], error.value.details["diagnostics"])
    assert any(diagnostic["code"] == "invalid_boundary" for diagnostic in diagnostics)


def test_spatial_rules_skip_invalid_geometry_but_evaluate_valid_peer(tmp_path: Path) -> None:
    package = geopackage(
        tmp_path / "invalid.gpkg",
        _features(
            [
                Polygon([(0, 0), (8, 8), (8, 0), (0, 8), (0, 0)]),
                LineString([(2, 2), (8, 8)]),
                Point(11, 5),
            ]
        ),
        spatial_index=False,
    )
    result = validate_through_core_and_cli(
        package,
        _contract(
            "{wkt: 'MULTIPOLYGON (((0 0, 4 0, 4 4, 0 4, 0 0)), ((6 6, 10 6, 10 10, 6 10, 6 6)))'}"
        ),
    )

    assert [(finding.rule_id, finding.target["feature_ref"]) for finding in result.findings] == [
        ("within_boundary", {"index": 1}),
        ("coordinate_range", {"index": 2}),
        ("geometry_valid", {"index": 0}),
    ]


def test_crs_mismatch_withholds_both_spatial_rules(tmp_path: Path) -> None:
    package = geopackage(
        tmp_path / "wrong-crs.gpkg", _features([Point(11, 5)], crs="EPSG:4326"), spatial_index=False
    )

    result = validate_through_core_and_cli(package, _contract("{bbox: [0, 0, 10, 10]}"))

    assert [finding.rule_id for finding in result.findings] == ["crs_matches"]
    assert result.rule_outcomes[0].status is RuleOutcomeStatus.NOT_EVALUATED
    assert result.rule_outcomes[1].status is RuleOutcomeStatus.NOT_EVALUATED
    assert result.rule_outcomes[0].root_blocking_finding_ids == ("F000001",)
