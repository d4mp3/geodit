from __future__ import annotations

from collections.abc import Mapping

import pytest
from shapely.geometry import LineString, Polygon

from geolint_core import (
    ContractValidationError,
    FeatureTarget,
    FieldTarget,
    RuleOutcomeStatus,
    load_validation_contract,
)
from geolint_core._dataset import (
    _Layer,
    _LogicalType,
    build_dataset,
    build_field,
    build_geometry_column,
    build_layer,
)
from support.contracts import contract, rule
from support.validation import evaluate, validate


def _points(name: str = "points") -> _Layer:
    return build_layer(name, fields=[build_field("point_id", _LogicalType.STRING, ["P-1"])])


def test_missing_layer_propagates_one_root_finding_through_transitive_dependencies() -> None:
    contract_bytes = contract(
        rule(
            "lines_line_id_type",
            "field_types",
            "{layer: lines, field: line_id, expected_type: string}",
            suggested_action="Store line_id as text.",
        ),
        rule(
            "lines_required_columns",
            "required_columns",
            "{layer: lines, columns: [line_id]}",
            suggested_action="Add line_id.",
        ),
        rule(
            "lines_required", "required_layers", "{layers: [lines]}", suggested_action="Add lines."
        ),
    )

    result = evaluate(build_dataset(_points()), contract_bytes)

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
    assert result.summary.rules_completed == 1
    assert result.summary.rules_not_evaluated == 2


def test_a_finding_on_one_field_withholds_only_the_rules_that_require_that_field() -> None:
    contract_bytes = contract(
        rule(
            "line_id_type",
            "field_types",
            "{layer: lines, field: line_id, expected_type: string}",
            suggested_action="Store line_id as text.",
        ),
        rule(
            "name_type",
            "field_types",
            "{layer: lines, field: name, expected_type: string}",
            suggested_action="Store name as text.",
        ),
        rule(
            "lines_required_columns",
            "required_columns",
            "{layer: lines, columns: [line_id, name]}",
            suggested_action="Add the missing column.",
        ),
        rule(
            "lines_required", "required_layers", "{layers: [lines]}", suggested_action="Add lines."
        ),
    )
    lines = build_layer("lines", fields=[build_field("name", _LogicalType.STRING, ["Main"])])

    result = evaluate(build_dataset(lines), contract_bytes)

    assert [(finding.rule_id, finding.target) for finding in result.findings] == [
        ("lines_required_columns", FieldTarget("lines", "line_id")),
    ]
    assert [
        (outcome.rule_id, outcome.status, outcome.root_blocking_finding_ids)
        for outcome in result.rule_outcomes
    ] == [
        ("line_id_type", RuleOutcomeStatus.NOT_EVALUATED, ("F000001",)),
        ("name_type", RuleOutcomeStatus.COMPLETED, ()),
        ("lines_required_columns", RuleOutcomeStatus.COMPLETED, ()),
        ("lines_required", RuleOutcomeStatus.COMPLETED, ()),
    ]


@pytest.mark.parametrize(
    ("rules", "expected_code"),
    [
        (
            (
                rule(
                    "lines_required_columns",
                    "required_columns",
                    "{layer: lines, columns: [line_id]}",
                    suggested_action="Add line_id.",
                ),
            ),
            "missing_prerequisite_provider",
        ),
        (
            (
                rule(
                    "lines_required_first",
                    "required_layers",
                    "{layers: [lines]}",
                    suggested_action="Add lines.",
                ),
                rule(
                    "lines_required_second",
                    "required_layers",
                    "{layers: [lines]}",
                    severity="critical",
                    suggested_action="Add lines.",
                ),
            ),
            "duplicate_prerequisite_provider",
        ),
        (
            (
                rule(
                    "lines_required",
                    "required_layers",
                    "{layers: [lines]}",
                    severity="warning",
                    suggested_action="Add lines.",
                ),
                rule(
                    "lines_required_columns",
                    "required_columns",
                    "{layer: lines, columns: [line_id]}",
                    suggested_action="Add line_id.",
                ),
            ),
            "non_blocking_prerequisite_provider",
        ),
    ],
)
def test_invalid_prerequisite_providers_are_contract_validation_failures(
    rules: tuple[str, ...],
    expected_code: str,
) -> None:
    with pytest.raises(ContractValidationError) as error:
        load_validation_contract(contract(*rules))

    diagnostics = error.value.details["diagnostics"]
    assert isinstance(diagnostics, tuple)
    assert expected_code in {
        diagnostic["code"] for diagnostic in diagnostics if isinstance(diagnostic, Mapping)
    }


def test_planning_failure_takes_precedence_over_unsupported_package_content() -> None:
    rules = (
        rule(
            "lines_required_columns",
            "required_columns",
            "{layer: lines, columns: [line_id]}",
            suggested_action="Add line_id.",
        ),
    )

    with pytest.raises(ContractValidationError) as error:
        validate(b"unsupported package", contract(*rules))

    assert error.value.details["diagnostics"] == (
        {
            "code": "missing_prerequisite_provider",
            "path": "$.rules[0]",
            "message": "No Rule provides the layer_present prerequisite.",
        },
    )


def test_semantically_repeated_rule_is_a_contract_validation_failure() -> None:
    rules = (
        rule(
            "lines_required", "required_layers", "{layers: [lines]}", suggested_action="Add lines."
        ),
        rule(
            "lines_required_columns",
            "required_columns",
            "{layer: lines, columns: [line_id]}",
            suggested_action="Add line_id.",
        ),
        rule(
            "line_id_text",
            "field_types",
            "{layer: lines, field: line_id, expected_type: string}",
            suggested_action="Store line_id as text.",
        ),
        rule(
            "line_id_integer",
            "field_types",
            "{layer: lines, field: line_id, expected_type: integer}",
            suggested_action="Store line_id as an integer.",
        ),
    )

    with pytest.raises(ContractValidationError) as error:
        load_validation_contract(contract(*rules))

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
        and diagnostic["path"] == "$.rules[0].<field>"
        for diagnostic in diagnostics
    )


def test_boundary_rules_require_a_contract_boundary() -> None:
    rules = (
        rule(
            "lines_within_boundary",
            "within_boundary",
            "{layer: lines}",
            suggested_action="Move lines inside the Boundary.",
        ),
    )

    with pytest.raises(ContractValidationError) as error:
        load_validation_contract(contract(*rules))

    diagnostics = error.value.details["diagnostics"]
    assert isinstance(diagnostics, tuple)
    assert any(
        isinstance(diagnostic, Mapping)
        and diagnostic["code"] == "missing_boundary"
        and diagnostic["path"] == "$.boundary"
        for diagnostic in diagnostics
    )


def test_non_blocking_coordinate_range_does_not_become_a_prerequisite() -> None:
    contract_bytes = contract(
        rule(
            "lines_within_boundary",
            "within_boundary",
            "{layer: lines}",
            suggested_action="Move lines inside the Boundary.",
        ),
        rule(
            "lines_coordinate_range",
            "coordinate_range",
            "{layer: lines}",
            severity="warning",
            suggested_action="Correct implausible coordinates.",
        ),
        rule(
            "lines_geometry_valid",
            "geometry_valid",
            "{layer: lines}",
            suggested_action="Repair line geometry.",
        ),
        rule(
            "lines_geometry_not_empty",
            "geometry_not_empty",
            "{layer: lines}",
            suggested_action="Add line geometry.",
        ),
        rule(
            "lines_crs_matches",
            "crs_matches",
            "{layer: lines}",
            suggested_action="Reproject lines.",
        ),
        rule(
            "lines_crs_present",
            "crs_present",
            "{layer: lines}",
            suggested_action="Assign a line CRS.",
        ),
        rule(
            "lines_required", "required_layers", "{layers: [lines]}", suggested_action="Add lines."
        ),
        boundary="{bbox: [0, 0, 10, 10]}",
    )

    result = evaluate(build_dataset(_points()), contract_bytes)

    assert result.rule_outcomes[0].status is RuleOutcomeStatus.NOT_EVALUATED
    assert result.rule_outcomes[0].root_blocking_finding_ids == ("F000001",)


def test_feature_masks_preserve_eligible_peers_without_blocking_the_consumer() -> None:
    geometries = [
        LineString([(1, 1), (2, 2)]),
        LineString(),
        LineString([(12, 12), (13, 13)]),
        Polygon([(20, 20), (22, 22), (22, 20), (20, 22), (20, 20)]),
    ]
    dataset = build_dataset(
        build_layer(
            "lines",
            fields=[build_field("sequence", _LogicalType.INTEGER, list(range(len(geometries))))],
            geometry=build_geometry_column(geometries, crs="EPSG:2180"),
        )
    )
    contract_bytes = contract(
        *(
            rule(
                "lines_within_boundary",
                "within_boundary",
                "{layer: lines}",
                suggested_action="Move lines inside the Boundary.",
            ),
            rule(
                "lines_geometry_valid",
                "geometry_valid",
                "{layer: lines}",
                suggested_action="Repair line geometry.",
            ),
            rule(
                "lines_geometry_not_empty",
                "geometry_not_empty",
                "{layer: lines}",
                suggested_action="Add line geometry.",
            ),
            rule(
                "lines_crs_matches",
                "crs_matches",
                "{layer: lines}",
                suggested_action="Reproject lines.",
            ),
            rule(
                "lines_crs_present",
                "crs_present",
                "{layer: lines}",
                suggested_action="Assign a line CRS.",
            ),
            rule(
                "lines_required",
                "required_layers",
                "{layers: [lines]}",
                suggested_action="Add lines.",
            ),
        ),
        boundary="{bbox: [0, 0, 10, 10]}",
    )

    result = evaluate(dataset, contract_bytes)

    assert [(finding.rule_id, finding.target) for finding in result.findings] == [
        ("lines_within_boundary", FeatureTarget("lines", 2)),
        ("lines_geometry_valid", FeatureTarget("lines", 3)),
        ("lines_geometry_not_empty", FeatureTarget("lines", 1)),
    ]
    within_boundary = result.rule_outcomes[0]
    assert within_boundary.status is RuleOutcomeStatus.COMPLETED
    assert within_boundary.root_blocking_finding_ids == ()


def test_all_catalog_dependencies_propagate_root_findings_in_declaration_order() -> None:
    contract_bytes = contract(
        rule(
            "lines_endpoints_near_points",
            "endpoint_near_feature",
            "{line_layer: lines, target_layer: points, max_distance_m: 10}",
            suggested_action="Move line endpoints near points.",
        ),
        rule(
            "lines_within_boundary",
            "within_boundary",
            "{layer: lines}",
            suggested_action="Move lines inside the Boundary.",
        ),
        rule(
            "lines_coordinate_range",
            "coordinate_range",
            "{layer: lines}",
            suggested_action="Correct line coordinates.",
        ),
        rule(
            "lines_geometry_valid",
            "geometry_valid",
            "{layer: lines}",
            suggested_action="Repair line geometry.",
        ),
        rule(
            "lines_geometry_not_empty",
            "geometry_not_empty",
            "{layer: lines}",
            suggested_action="Add line geometry.",
        ),
        rule(
            "lines_crs_matches",
            "crs_matches",
            "{layer: lines}",
            suggested_action="Reproject lines.",
        ),
        rule(
            "lines_crs_present",
            "crs_present",
            "{layer: lines}",
            suggested_action="Assign a line CRS.",
        ),
        rule(
            "line_ids_unique",
            "unique_values",
            "{layer: lines, field: line_id, null_policy: reject}",
            suggested_action="Make line IDs unique.",
        ),
        rule(
            "line_id_type",
            "field_types",
            "{layer: lines, field: line_id, expected_type: string}",
            suggested_action="Store line IDs as text.",
        ),
        rule(
            "lines_required_columns",
            "required_columns",
            "{layer: lines, columns: [line_id]}",
            suggested_action="Add line_id.",
        ),
        rule(
            "points_geometry_valid",
            "geometry_valid",
            "{layer: points}",
            suggested_action="Repair point geometry.",
        ),
        rule(
            "points_geometry_not_empty",
            "geometry_not_empty",
            "{layer: points}",
            suggested_action="Add point geometry.",
        ),
        rule(
            "points_crs_matches",
            "crs_matches",
            "{layer: points}",
            suggested_action="Reproject points.",
        ),
        rule(
            "points_crs_present",
            "crs_present",
            "{layer: points}",
            suggested_action="Assign a point CRS.",
        ),
        rule(
            "required_layers",
            "required_layers",
            "{layers: [lines, points]}",
            suggested_action="Add missing layers.",
        ),
        boundary="{bbox: [0, 0, 10, 10]}",
    )

    result = evaluate(build_dataset(_points("unrelated")), contract_bytes)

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
