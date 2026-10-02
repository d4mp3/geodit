from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

import numpy as np
import pyogrio.raw
import pytest
from click.testing import CliRunner
from shapely import to_wkb
from shapely.geometry import LineString, Polygon

from geolint_cli.main import click_cli as cli
from geolint_core import (
    ContractValidationError,
    ExecutionControl,
    ResourceBudget,
    RuleOutcomeStatus,
    ValidationResult,
    load_validation_contract,
    validate_delivery_package,
)


def _geopackage_bytes(path: Path, layer: str = "points") -> bytes:
    pyogrio.raw.write(
        path,
        None,
        [np.asarray(["P-1"], dtype=object)],
        ["point_id"],
        layer=layer,
        driver="GPKG",
    )
    return path.read_bytes()


def _validate(package_bytes: bytes, contract_bytes: bytes) -> ValidationResult:
    return validate_delivery_package(
        package_bytes,
        contract_bytes,
        resource_budget=ResourceBudget.phase01_local_v1(),
        execution_control=ExecutionControl(max_elapsed_seconds=1.0),
    )


def _contract_with_rules(rules: str, boundary: str = "") -> bytes:
    return f"""\
schema_version: 1
contract_id: phase01-reference
contract_version: 1.0.0
expected_crs: EPSG:2180
{boundary}rules:
{rules}
""".encode()


def test_missing_layer_propagates_one_root_finding_through_transitive_dependencies(
    tmp_path: Path,
) -> None:
    contract_bytes = b"""\
schema_version: 1
contract_id: phase01-reference
contract_version: 1.0.0
expected_crs: EPSG:2180
rules:
  - rule_id: lines_line_id_type
    type: field_types
    severity: error
    suggested_action: Store line_id as text.
    config: {layer: lines, field: line_id, expected_type: string}
  - rule_id: lines_required_columns
    type: required_columns
    severity: error
    suggested_action: Add line_id.
    config: {layer: lines, columns: [line_id]}
  - rule_id: lines_required
    type: required_layers
    severity: error
    suggested_action: Add lines.
    config: {layers: [lines]}
"""

    result = _validate(_geopackage_bytes(tmp_path / "source.gpkg"), contract_bytes)

    assert tuple(finding.rule_id for finding in result.findings) == ("lines_required",)
    assert tuple(outcome.rule_id for outcome in result.rule_outcomes) == (
        "lines_line_id_type",
        "lines_required_columns",
        "lines_required",
    )
    assert tuple(outcome.status for outcome in result.rule_outcomes) == (
        RuleOutcomeStatus.NOT_EVALUATED,
        RuleOutcomeStatus.NOT_EVALUATED,
        RuleOutcomeStatus.COMPLETED,
    )
    assert tuple(outcome.root_blocking_finding_ids for outcome in result.rule_outcomes) == (
        ("F000001",),
        ("F000001",),
        (),
    )
    assert result.summary["rules_completed"] == 1
    assert result.summary["rules_not_evaluated"] == 2


@pytest.mark.parametrize(
    ("rules", "expected_code"),
    [
        (
            """\
  - rule_id: lines_required_columns
    type: required_columns
    severity: error
    suggested_action: Add line_id.
    config: {layer: lines, columns: [line_id]}
""",
            "missing_prerequisite_provider",
        ),
        (
            """\
  - rule_id: lines_required_first
    type: required_layers
    severity: error
    suggested_action: Add lines.
    config: {layers: [lines]}
  - rule_id: lines_required_second
    type: required_layers
    severity: critical
    suggested_action: Add lines.
    config: {layers: [lines]}
""",
            "duplicate_prerequisite_provider",
        ),
        (
            """\
  - rule_id: lines_required
    type: required_layers
    severity: warning
    suggested_action: Add lines.
    config: {layers: [lines]}
  - rule_id: lines_required_columns
    type: required_columns
    severity: error
    suggested_action: Add line_id.
    config: {layer: lines, columns: [line_id]}
""",
            "non_blocking_prerequisite_provider",
        ),
    ],
)
def test_invalid_prerequisite_providers_are_contract_validation_failures(
    rules: str,
    expected_code: str,
) -> None:
    with pytest.raises(ContractValidationError) as error:
        load_validation_contract(_contract_with_rules(rules))

    diagnostics = error.value.details["diagnostics"]
    assert isinstance(diagnostics, tuple)
    assert expected_code in {
        diagnostic["code"] for diagnostic in diagnostics if isinstance(diagnostic, Mapping)
    }


def test_planning_failure_takes_precedence_over_unsupported_package_content() -> None:
    rules = """\
  - rule_id: lines_required_columns
    type: required_columns
    severity: error
    suggested_action: Add line_id.
    config: {layer: lines, columns: [line_id]}
"""

    with pytest.raises(ContractValidationError) as error:
        _validate(b"unsupported package", _contract_with_rules(rules))

    assert error.value.details["diagnostics"] == (
        {
            "code": "missing_prerequisite_provider",
            "path": "$.rules[0]",
            "message": "No Rule provides the layer_present prerequisite for 'lines'.",
        },
    )


def test_semantically_repeated_rule_is_a_contract_validation_failure() -> None:
    rules = """\
  - rule_id: lines_required
    type: required_layers
    severity: error
    suggested_action: Add lines.
    config: {layers: [lines]}
  - rule_id: lines_required_columns
    type: required_columns
    severity: error
    suggested_action: Add line_id.
    config: {layer: lines, columns: [line_id]}
  - rule_id: line_id_text
    type: field_types
    severity: error
    suggested_action: Store line_id as text.
    config: {layer: lines, field: line_id, expected_type: string}
  - rule_id: line_id_integer
    type: field_types
    severity: error
    suggested_action: Store line_id as an integer.
    config: {layer: lines, field: line_id, expected_type: integer}
"""

    with pytest.raises(ContractValidationError) as error:
        load_validation_contract(_contract_with_rules(rules))

    diagnostics = error.value.details["diagnostics"]
    assert isinstance(diagnostics, tuple)
    assert {
        diagnostic["code"] for diagnostic in diagnostics if isinstance(diagnostic, Mapping)
    } == {"repeated_rule_selector"}


def test_contract_cannot_declare_dependency_edges() -> None:
    contract_bytes = b"""\
schema_version: 1
contract_id: phase01-reference
contract_version: 1.0.0
expected_crs: EPSG:2180
rules:
  - rule_id: lines_required
    type: required_layers
    severity: error
    suggested_action: Add lines.
    depends_on: [another_rule]
    config: {layers: [lines]}
"""

    with pytest.raises(ContractValidationError) as error:
        load_validation_contract(contract_bytes)

    diagnostics = error.value.details["diagnostics"]
    assert isinstance(diagnostics, tuple)
    assert any(
        isinstance(diagnostic, Mapping)
        and diagnostic["code"] == "unknown_field"
        and diagnostic["path"] == "$.rules[0].depends_on"
        for diagnostic in diagnostics
    )


def test_boundary_rules_require_a_contract_boundary() -> None:
    rules = """\
  - rule_id: lines_within_boundary
    type: within_boundary
    severity: error
    suggested_action: Move lines inside the Boundary.
    config: {layer: lines}
"""

    with pytest.raises(ContractValidationError) as error:
        load_validation_contract(_contract_with_rules(rules))

    diagnostics = error.value.details["diagnostics"]
    assert isinstance(diagnostics, tuple)
    assert any(
        isinstance(diagnostic, Mapping)
        and diagnostic["code"] == "missing_boundary"
        and diagnostic["path"] == "$.boundary"
        for diagnostic in diagnostics
    )


def test_non_blocking_coordinate_range_does_not_become_a_prerequisite(
    tmp_path: Path,
) -> None:
    contract_bytes = b"""\
schema_version: 1
contract_id: phase01-reference
contract_version: 1.0.0
expected_crs: EPSG:2180
boundary: {bbox: [0, 0, 10, 10]}
rules:
  - rule_id: lines_within_boundary
    type: within_boundary
    severity: error
    suggested_action: Move lines inside the Boundary.
    config: {layer: lines}
  - rule_id: lines_coordinate_range
    type: coordinate_range
    severity: warning
    suggested_action: Correct implausible coordinates.
    config: {layer: lines}
  - rule_id: lines_geometry_valid
    type: geometry_valid
    severity: error
    suggested_action: Repair line geometry.
    config: {layer: lines}
  - rule_id: lines_geometry_not_empty
    type: geometry_not_empty
    severity: error
    suggested_action: Add line geometry.
    config: {layer: lines}
  - rule_id: lines_crs_matches
    type: crs_matches
    severity: error
    suggested_action: Reproject lines.
    config: {layer: lines}
  - rule_id: lines_crs_present
    type: crs_present
    severity: error
    suggested_action: Assign a line CRS.
    config: {layer: lines}
  - rule_id: lines_required
    type: required_layers
    severity: error
    suggested_action: Add lines.
    config: {layers: [lines]}
"""

    result = _validate(_geopackage_bytes(tmp_path / "source.gpkg"), contract_bytes)

    assert result.rule_outcomes[0].status is RuleOutcomeStatus.NOT_EVALUATED
    assert result.rule_outcomes[0].root_blocking_finding_ids == ("F000001",)


def test_feature_masks_preserve_eligible_peers_without_blocking_the_consumer(
    tmp_path: Path,
) -> None:
    path = tmp_path / "source.gpkg"
    geometries = [
        LineString([(1, 1), (2, 2)]),
        LineString(),
        LineString([(12, 12), (13, 13)]),
        Polygon([(20, 20), (22, 22), (22, 20), (20, 22), (20, 20)]),
    ]
    pyogrio.raw.write(
        path,
        np.asarray([to_wkb(geometry) for geometry in geometries], dtype=object),
        [np.arange(len(geometries), dtype=np.int64)],
        ["sequence"],
        layer="lines",
        driver="GPKG",
        geometry_type="Unknown",
        crs="EPSG:2180",
        layer_options={"SPATIAL_INDEX": "NO"},
    )
    contract_bytes = _contract_with_rules(
        """\
  - rule_id: lines_within_boundary
    type: within_boundary
    severity: error
    suggested_action: Move lines inside the Boundary.
    config: {layer: lines}
  - rule_id: lines_geometry_valid
    type: geometry_valid
    severity: error
    suggested_action: Repair line geometry.
    config: {layer: lines}
  - rule_id: lines_geometry_not_empty
    type: geometry_not_empty
    severity: error
    suggested_action: Add line geometry.
    config: {layer: lines}
  - rule_id: lines_crs_matches
    type: crs_matches
    severity: error
    suggested_action: Reproject lines.
    config: {layer: lines}
  - rule_id: lines_crs_present
    type: crs_present
    severity: error
    suggested_action: Assign a line CRS.
    config: {layer: lines}
  - rule_id: lines_required
    type: required_layers
    severity: error
    suggested_action: Add lines.
    config: {layers: [lines]}
""",
        boundary="boundary: {bbox: [0, 0, 10, 10]}\n",
    )

    result = _validate(path.read_bytes(), contract_bytes)

    assert [(finding.rule_id, finding.target["feature_ref"]) for finding in result.findings] == [
        ("lines_within_boundary", {"index": 2}),
        ("lines_geometry_valid", {"index": 3}),
        ("lines_geometry_not_empty", {"index": 1}),
    ]
    within_boundary = result.rule_outcomes[0]
    assert within_boundary.status is RuleOutcomeStatus.COMPLETED
    assert within_boundary.root_blocking_finding_ids == ()


def test_all_catalog_dependencies_propagate_root_findings_in_declaration_order(
    tmp_path: Path,
) -> None:
    contract_bytes = b"""\
schema_version: 1
contract_id: phase01-reference
contract_version: 1.0.0
expected_crs: EPSG:2180
boundary: {bbox: [0, 0, 10, 10]}
rules:
  - rule_id: lines_endpoints_near_points
    type: endpoint_near_feature
    severity: error
    suggested_action: Move line endpoints near points.
    config: {line_layer: lines, target_layer: points, max_distance_m: 10}
  - rule_id: lines_within_boundary
    type: within_boundary
    severity: error
    suggested_action: Move lines inside the Boundary.
    config: {layer: lines}
  - rule_id: lines_coordinate_range
    type: coordinate_range
    severity: error
    suggested_action: Correct line coordinates.
    config: {layer: lines}
  - rule_id: lines_geometry_valid
    type: geometry_valid
    severity: error
    suggested_action: Repair line geometry.
    config: {layer: lines}
  - rule_id: lines_geometry_not_empty
    type: geometry_not_empty
    severity: error
    suggested_action: Add line geometry.
    config: {layer: lines}
  - rule_id: lines_crs_matches
    type: crs_matches
    severity: error
    suggested_action: Reproject lines.
    config: {layer: lines}
  - rule_id: lines_crs_present
    type: crs_present
    severity: error
    suggested_action: Assign a line CRS.
    config: {layer: lines}
  - rule_id: line_ids_unique
    type: unique_values
    severity: error
    suggested_action: Make line IDs unique.
    config: {layer: lines, field: line_id, null_policy: reject}
  - rule_id: line_id_type
    type: field_types
    severity: error
    suggested_action: Store line IDs as text.
    config: {layer: lines, field: line_id, expected_type: string}
  - rule_id: lines_required_columns
    type: required_columns
    severity: error
    suggested_action: Add line_id.
    config: {layer: lines, columns: [line_id]}
  - rule_id: points_geometry_valid
    type: geometry_valid
    severity: error
    suggested_action: Repair point geometry.
    config: {layer: points}
  - rule_id: points_geometry_not_empty
    type: geometry_not_empty
    severity: error
    suggested_action: Add point geometry.
    config: {layer: points}
  - rule_id: points_crs_matches
    type: crs_matches
    severity: error
    suggested_action: Reproject points.
    config: {layer: points}
  - rule_id: points_crs_present
    type: crs_present
    severity: error
    suggested_action: Assign a point CRS.
    config: {layer: points}
  - rule_id: required_layers
    type: required_layers
    severity: error
    suggested_action: Add missing layers.
    config: {layers: [lines, points]}
"""

    result = _validate(
        _geopackage_bytes(tmp_path / "source.gpkg", "unrelated"),
        contract_bytes,
    )

    assert tuple(finding.rule_id for finding in result.findings) == (
        "required_layers",
        "required_layers",
    )
    assert tuple(outcome.rule_id for outcome in result.rule_outcomes) == (
        "lines_endpoints_near_points",
        "lines_within_boundary",
        "lines_coordinate_range",
        "lines_geometry_valid",
        "lines_geometry_not_empty",
        "lines_crs_matches",
        "lines_crs_present",
        "line_ids_unique",
        "line_id_type",
        "lines_required_columns",
        "points_geometry_valid",
        "points_geometry_not_empty",
        "points_crs_matches",
        "points_crs_present",
        "required_layers",
    )
    assert result.rule_outcomes[0].root_blocking_finding_ids == (
        "F000001",
        "F000002",
    )
    assert all(
        outcome.status is RuleOutcomeStatus.NOT_EVALUATED for outcome in result.rule_outcomes[:-1]
    )
    assert result.rule_outcomes[-1].status is RuleOutcomeStatus.COMPLETED


def test_cli_exposes_transitive_root_blocking_outcomes(tmp_path: Path) -> None:
    delivery_path = tmp_path / "source.gpkg"
    contract_path = tmp_path / "contract.yml"
    delivery_path.write_bytes(_geopackage_bytes(tmp_path / "generated.gpkg"))
    contract_path.write_bytes(
        _contract_with_rules(
            """\
  - rule_id: lines_line_id_type
    type: field_types
    severity: error
    suggested_action: Store line_id as text.
    config: {layer: lines, field: line_id, expected_type: string}
  - rule_id: lines_required_columns
    type: required_columns
    severity: error
    suggested_action: Add line_id.
    config: {layer: lines, columns: [line_id]}
  - rule_id: lines_required
    type: required_layers
    severity: error
    suggested_action: Add lines.
    config: {layers: [lines]}
"""
        )
    )

    cli_result = CliRunner().invoke(
        cli,
        ["validate", str(delivery_path), "--contract", str(contract_path)],
    )

    document = json.loads(cli_result.stdout_bytes)
    assert cli_result.exit_code == 1
    assert [outcome["status"] for outcome in document["rule_outcomes"]] == [
        "not_evaluated",
        "not_evaluated",
        "completed",
    ]
    assert [outcome["root_blocking_finding_ids"] for outcome in document["rule_outcomes"]] == [
        ["F000001"],
        ["F000001"],
        [],
    ]
