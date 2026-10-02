from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner

from conformance_surfaces import validate_through_core_and_cli
from geolint_cli.main import click_cli
from geolint_core import ContractValidationError, ExecutionControl, ResourceBudget

_RULE = """\
  - rule_id: {rule_id}
    type: {rule_type}
    severity: error
    suggested_action: Fix the Dataset.
    config: {config}
"""
_LINES_REQUIRED = _RULE.format(
    rule_id="lines_required", rule_type="required_layers", config="{layers: [lines]}"
)
_LINE_ID_REQUIRED = _RULE.format(
    rule_id="line_id_required",
    rule_type="required_columns",
    config="{layer: lines, columns: [line_id]}",
)
_LINES_SPATIALLY_USABLE = (
    _LINES_REQUIRED
    + _RULE.format(rule_id="lines_crs", rule_type="crs_present", config="{layer: lines}")
    + _RULE.format(rule_id="lines_crs_matches", rule_type="crs_matches", config="{layer: lines}")
    + _RULE.format(
        rule_id="lines_not_empty", rule_type="geometry_not_empty", config="{layer: lines}"
    )
    + _RULE.format(rule_id="lines_valid", rule_type="geometry_valid", config="{layer: lines}")
)
_POINTS_SPATIALLY_USABLE = (
    _RULE.format(
        rule_id="points_required", rule_type="required_layers", config="{layers: [points]}"
    )
    + _RULE.format(rule_id="points_crs", rule_type="crs_present", config="{layer: points}")
    + _RULE.format(rule_id="points_crs_matches", rule_type="crs_matches", config="{layer: points}")
    + _RULE.format(
        rule_id="points_not_empty", rule_type="geometry_not_empty", config="{layer: points}"
    )
    + _RULE.format(rule_id="points_valid", rule_type="geometry_valid", config="{layer: points}")
)
_INVALID_ENDPOINT_CRS = (
    "invalid_endpoint_crs",
    "$.expected_crs",
    "endpoint_near_feature requires a projected CRS with compatible known metre conversions.",
)
_MISSING_BOUNDARY = (
    "missing_boundary",
    "$.boundary",
    "Boundary is required by coordinate_range and within_boundary Rules.",
)
_BOUNDARY = "boundary: {bbox: [0, 0, 10, 10]}\n"


def _contract(rules: str, boundary: str = "", expected_crs: str = "EPSG:2180") -> bytes:
    return (
        "schema_version: 1\n"
        "contract_id: phase01-reference\n"
        "contract_version: 1.0.0\n"
        f"expected_crs: {expected_crs}\n"
        f"{boundary}"
        f"rules:\n{rules}"
    ).encode()


@pytest.mark.parametrize(
    ("rules", "expected"),
    [
        pytest.param(
            _RULE.format(rule_id="a", rule_type="required_layers", config="{unexpected: 1}"),
            (
                (
                    "missing_required_field",
                    "$.rules[0].config.layers",
                    "required_layers config is missing layers.",
                ),
                (
                    "unknown_field",
                    "$.rules[0].config.unexpected",
                    "required_layers config contains an unknown field.",
                ),
            ),
            id="required_layers-missing-layers-is-not-also-invalid",
        ),
        pytest.param(
            _RULE.format(rule_id="a", rule_type="required_layers", config="{layers: lines}"),
            (
                (
                    "invalid_rule_config",
                    "$.rules[0].config.layers",
                    "required_layers layers must be a non-empty sequence.",
                ),
            ),
            id="required_layers-layers-not-a-sequence",
        ),
        pytest.param(
            _RULE.format(
                rule_id="a", rule_type="required_layers", config="{layers: [lines, 1, lines]}"
            ),
            (
                (
                    "invalid_layer_name",
                    "$.rules[0].config.layers[1]",
                    "required_layers layer names must be non-empty text.",
                ),
                (
                    "duplicate_layer_name",
                    "$.rules[0].config.layers[2]",
                    "required_layers layer names must be unique.",
                ),
            ),
            id="required_layers-invalid-and-duplicate-names",
        ),
        pytest.param(
            _RULE.format(rule_id="a", rule_type="required_columns", config="{unexpected: 1}"),
            (
                (
                    "invalid_rule_config",
                    "$.rules[0].config.columns",
                    "required_columns columns must be a non-empty sequence.",
                ),
                (
                    "missing_required_field",
                    "$.rules[0].config.columns",
                    "required_columns config is missing columns.",
                ),
                (
                    "invalid_layer_name",
                    "$.rules[0].config.layer",
                    "Rule layer must be non-empty text.",
                ),
                (
                    "missing_required_field",
                    "$.rules[0].config.layer",
                    "required_columns config is missing layer.",
                ),
                (
                    "unknown_field",
                    "$.rules[0].config.unexpected",
                    "required_columns config contains an unknown field.",
                ),
            ),
            id="required_columns-missing-fields-are-also-invalid",
        ),
        pytest.param(
            _LINES_REQUIRED
            + _RULE.format(
                rule_id="b",
                rule_type="required_columns",
                config="{layer: lines, columns: [line_id, '', line_id]}",
            ),
            (
                (
                    "invalid_column_name",
                    "$.rules[1].config.columns[1]",
                    "Rule column must be non-empty text.",
                ),
                (
                    "duplicate_column_name",
                    "$.rules[1].config.columns[2]",
                    "Rule column names must be unique.",
                ),
            ),
            id="required_columns-invalid-and-duplicate-names",
        ),
        pytest.param(
            _RULE.format(rule_id="a", rule_type="field_types", config="{}"),
            (
                (
                    "invalid_expected_type",
                    "$.rules[0].config.expected_type",
                    "field_types expected_type must be a schema-v1 logical scalar type.",
                ),
                (
                    "missing_required_field",
                    "$.rules[0].config.expected_type",
                    "field_types config is missing expected_type.",
                ),
                (
                    "invalid_field_name",
                    "$.rules[0].config.field",
                    "Rule field must be non-empty text.",
                ),
                (
                    "missing_required_field",
                    "$.rules[0].config.field",
                    "field_types config is missing field.",
                ),
                (
                    "invalid_layer_name",
                    "$.rules[0].config.layer",
                    "Rule layer must be non-empty text.",
                ),
                (
                    "missing_required_field",
                    "$.rules[0].config.layer",
                    "field_types config is missing layer.",
                ),
            ),
            id="field_types-missing-fields-are-also-invalid",
        ),
        pytest.param(
            _LINES_REQUIRED
            + _LINE_ID_REQUIRED
            + _RULE.format(
                rule_id="c",
                rule_type="field_types",
                config="{layer: lines, field: line_id, expected_type: " + "x" * 4097 + "}",
            ),
            (
                (
                    "invalid_expected_type",
                    "$.rules[2].config.expected_type",
                    "field_types expected_type must be a schema-v1 logical scalar type.",
                ),
                (
                    "text_too_large",
                    "$.rules[2].config.expected_type",
                    "Validation Contract text exceeds the byte limit.",
                ),
            ),
            id="field_types-oversized-choice-is-also-too-large",
        ),
        pytest.param(
            _LINES_REQUIRED
            + _LINE_ID_REQUIRED
            + _RULE.format(
                rule_id="c",
                rule_type="field_types",
                config="{layer: lines, field: line_id, expected_type: string}",
            )
            + _RULE.format(
                rule_id="d",
                rule_type="field_types",
                config="{layer: lines, field: line_id, expected_type: integer}",
            ),
            (
                (
                    "repeated_rule_selector",
                    "$.rules[2]",
                    "Only one Rule of this type may use the same exact selector.",
                ),
                (
                    "repeated_rule_selector",
                    "$.rules[3]",
                    "Only one Rule of this type may use the same exact selector.",
                ),
            ),
            id="field_types-repeated-selector",
        ),
        pytest.param(
            _LINES_REQUIRED
            + _RULE.format(
                rule_id="b", rule_type="required_layers", config="{layers: [points, lines]}"
            ),
            (
                (
                    "duplicate_prerequisite_provider",
                    "$.rules[0]",
                    "More than one Rule provides the layer_present prerequisite for 'lines'.",
                ),
                (
                    "duplicate_prerequisite_provider",
                    "$.rules[1]",
                    "More than one Rule provides the layer_present prerequisite for 'lines'.",
                ),
            ),
            id="required_layers-duplicate-provider",
        ),
        pytest.param(
            _RULE.format(rule_id="a", rule_type="crs_present", config="{unexpected: 1}"),
            (
                (
                    "invalid_layer_name",
                    "$.rules[0].config.layer",
                    "Rule layer must be non-empty text.",
                ),
                (
                    "missing_required_field",
                    "$.rules[0].config.layer",
                    "crs_present config is missing layer.",
                ),
                (
                    "unknown_field",
                    "$.rules[0].config.unexpected",
                    "crs_present config contains an unknown field.",
                ),
            ),
            id="crs_present-missing-layer-is-also-invalid",
        ),
        pytest.param(
            _RULE.format(rule_id="a", rule_type="crs_matches", config="{layer: '', extra: 1}"),
            (
                (
                    "unknown_field",
                    "$.rules[0].config.extra",
                    "crs_matches config contains an unknown field.",
                ),
                (
                    "invalid_layer_name",
                    "$.rules[0].config.layer",
                    "Rule layer must be non-empty text.",
                ),
            ),
            id="crs_matches-empty-layer-and-unknown-field",
        ),
        pytest.param(
            _LINES_REQUIRED
            + _RULE.format(rule_id="b", rule_type="crs_present", config="{layer: lines}")
            + _RULE.format(rule_id="c", rule_type="crs_present", config="{layer: lines}"),
            (
                (
                    "duplicate_prerequisite_provider",
                    "$.rules[1]",
                    "More than one Rule provides the crs_present prerequisite for 'lines'.",
                ),
                (
                    "repeated_rule_selector",
                    "$.rules[1]",
                    "Only one Rule of this type may use the same exact selector.",
                ),
                (
                    "duplicate_prerequisite_provider",
                    "$.rules[2]",
                    "More than one Rule provides the crs_present prerequisite for 'lines'.",
                ),
                (
                    "repeated_rule_selector",
                    "$.rules[2]",
                    "Only one Rule of this type may use the same exact selector.",
                ),
            ),
            id="crs_present-repeated-selector-and-duplicate-provider",
        ),
        pytest.param(
            _LINES_REQUIRED
            + _RULE.format(rule_id="b", rule_type="crs_matches", config="{layer: lines}"),
            (
                (
                    "missing_prerequisite_provider",
                    "$.rules[1]",
                    "No Rule provides the crs_present prerequisite for 'lines'.",
                ),
            ),
            id="crs_matches-requires-a-crs_present-provider",
        ),
        pytest.param(
            _RULE.format(rule_id="a", rule_type="geometry_not_empty", config="{unexpected: 1}"),
            (
                (
                    "invalid_layer_name",
                    "$.rules[0].config.layer",
                    "Rule layer must be non-empty text.",
                ),
                (
                    "missing_required_field",
                    "$.rules[0].config.layer",
                    "geometry_not_empty config is missing layer.",
                ),
                (
                    "unknown_field",
                    "$.rules[0].config.unexpected",
                    "geometry_not_empty config contains an unknown field.",
                ),
            ),
            id="geometry_not_empty-missing-layer-is-also-invalid",
        ),
        pytest.param(
            _RULE.format(rule_id="a", rule_type="geometry_valid", config="{layer: '', extra: 1}"),
            (
                (
                    "unknown_field",
                    "$.rules[0].config.extra",
                    "geometry_valid config contains an unknown field.",
                ),
                (
                    "invalid_layer_name",
                    "$.rules[0].config.layer",
                    "Rule layer must be non-empty text.",
                ),
            ),
            id="geometry_valid-empty-layer-and-unknown-field",
        ),
        pytest.param(
            _LINES_REQUIRED
            + _RULE.format(rule_id="b", rule_type="geometry_valid", config="{layer: lines}"),
            (
                (
                    "missing_prerequisite_provider",
                    "$.rules[1]",
                    "No Rule provides the geometry_usable prerequisite for 'lines'.",
                ),
            ),
            id="geometry_valid-requires-a-geometry_not_empty-provider",
        ),
        pytest.param(
            _LINES_REQUIRED
            + _RULE.format(rule_id="b", rule_type="geometry_not_empty", config="{layer: lines}")
            + _RULE.format(rule_id="c", rule_type="geometry_not_empty", config="{layer: lines}"),
            (
                (
                    "duplicate_prerequisite_provider",
                    "$.rules[1]",
                    "More than one Rule provides the geometry_usable prerequisite for 'lines'.",
                ),
                (
                    "repeated_rule_selector",
                    "$.rules[1]",
                    "Only one Rule of this type may use the same exact selector.",
                ),
                (
                    "duplicate_prerequisite_provider",
                    "$.rules[2]",
                    "More than one Rule provides the geometry_usable prerequisite for 'lines'.",
                ),
                (
                    "repeated_rule_selector",
                    "$.rules[2]",
                    "Only one Rule of this type may use the same exact selector.",
                ),
            ),
            id="geometry_not_empty-repeated-selector-and-duplicate-provider",
        ),
        pytest.param(
            _RULE.format(rule_id="a", rule_type="coordinate_range", config="{}"),
            (
                _MISSING_BOUNDARY,
                (
                    "invalid_layer_name",
                    "$.rules[0].config.layer",
                    "Rule layer must be non-empty text.",
                ),
                (
                    "missing_required_field",
                    "$.rules[0].config.layer",
                    "coordinate_range config is missing layer.",
                ),
            ),
            id="coordinate_range-missing-layer-and-boundary",
        ),
        pytest.param(
            _RULE.format(rule_id="a", rule_type="within_boundary", config="lines"),
            (
                _MISSING_BOUNDARY,
                (
                    "invalid_rule_config",
                    "$.rules[0].config",
                    "Rule config must be a mapping.",
                ),
            ),
            id="within_boundary-needs-boundary-even-with-invalid-config",
        ),
        pytest.param(
            _RULE.format(rule_id="a", rule_type="unique_values", config="{unexpected: 1}"),
            (
                (
                    "invalid_field_name",
                    "$.rules[0].config.field",
                    "Rule field must be non-empty text.",
                ),
                (
                    "missing_required_field",
                    "$.rules[0].config.field",
                    "unique_values config is missing field.",
                ),
                (
                    "invalid_layer_name",
                    "$.rules[0].config.layer",
                    "Rule layer must be non-empty text.",
                ),
                (
                    "missing_required_field",
                    "$.rules[0].config.layer",
                    "unique_values config is missing layer.",
                ),
                (
                    "invalid_null_policy",
                    "$.rules[0].config.null_policy",
                    "unique_values null_policy must be reject or ignore.",
                ),
                (
                    "missing_required_field",
                    "$.rules[0].config.null_policy",
                    "unique_values config is missing null_policy.",
                ),
                (
                    "unknown_field",
                    "$.rules[0].config.unexpected",
                    "unique_values config contains an unknown field.",
                ),
            ),
            id="unique_values-missing-fields-are-also-invalid",
        ),
        pytest.param(
            _LINES_REQUIRED
            + _LINE_ID_REQUIRED
            + _RULE.format(
                rule_id="c",
                rule_type="unique_values",
                config="{layer: lines, field: '', null_policy: " + "x" * 4097 + "}",
            ),
            (
                (
                    "invalid_field_name",
                    "$.rules[2].config.field",
                    "Rule field must be non-empty text.",
                ),
                (
                    "invalid_null_policy",
                    "$.rules[2].config.null_policy",
                    "unique_values null_policy must be reject or ignore.",
                ),
                (
                    "text_too_large",
                    "$.rules[2].config.null_policy",
                    "Validation Contract text exceeds the byte limit.",
                ),
            ),
            id="unique_values-empty-field-and-oversized-null-policy",
        ),
        pytest.param(
            _LINES_REQUIRED
            + _LINE_ID_REQUIRED
            + _RULE.format(
                rule_id="c",
                rule_type="unique_values",
                config="{layer: lines, field: line_id, null_policy: reject}",
            )
            + _RULE.format(
                rule_id="d",
                rule_type="unique_values",
                config="{layer: lines, field: line_id, null_policy: ignore}",
            ),
            (
                (
                    "repeated_rule_selector",
                    "$.rules[2]",
                    "Only one Rule of this type may use the same exact selector.",
                ),
                (
                    "repeated_rule_selector",
                    "$.rules[3]",
                    "Only one Rule of this type may use the same exact selector.",
                ),
            ),
            id="unique_values-repeated-selector",
        ),
        pytest.param(
            _LINES_REQUIRED
            + _RULE.format(
                rule_id="b",
                rule_type="unique_values",
                config="{layer: lines, field: line_id, null_policy: reject}",
            ),
            (
                (
                    "missing_prerequisite_provider",
                    "$.rules[1]",
                    "No Rule provides the field_present prerequisite for 'lines', 'line_id'.",
                ),
            ),
            id="unique_values-requires-a-field_present-provider",
        ),
    ],
)
def test_rule_type_diagnostics_keep_their_exact_wording(
    rules: str,
    expected: tuple[tuple[str, str, str], ...],
) -> None:
    assert _diagnostics(_contract(rules)) == expected


@pytest.mark.parametrize(
    ("rules", "expected"),
    [
        pytest.param(
            _LINES_SPATIALLY_USABLE
            + _RULE.format(rule_id="f", rule_type="within_boundary", config="{layer: lines}")
            + _RULE.format(rule_id="g", rule_type="within_boundary", config="{layer: lines}"),
            (
                (
                    "repeated_rule_selector",
                    "$.rules[5]",
                    "Only one Rule of this type may use the same exact selector.",
                ),
                (
                    "repeated_rule_selector",
                    "$.rules[6]",
                    "Only one Rule of this type may use the same exact selector.",
                ),
            ),
            id="within_boundary-repeated-selector",
        ),
        pytest.param(
            _LINES_REQUIRED
            + _RULE.format(rule_id="b", rule_type="coordinate_range", config="{layer: lines}"),
            (
                (
                    "missing_prerequisite_provider",
                    "$.rules[1]",
                    "No Rule provides the crs_matches prerequisite for 'lines'.",
                ),
                (
                    "missing_prerequisite_provider",
                    "$.rules[1]",
                    "No Rule provides the geometry_usable prerequisite for 'lines'.",
                ),
                (
                    "missing_prerequisite_provider",
                    "$.rules[1]",
                    "No Rule provides the geometry_valid prerequisite for 'lines'.",
                ),
            ),
            id="coordinate_range-requires-spatial-providers",
        ),
    ],
)
def test_boundary_rule_type_plan_diagnostics_keep_their_exact_wording(
    rules: str,
    expected: tuple[tuple[str, str, str], ...],
) -> None:
    assert _diagnostics(_contract(rules, _BOUNDARY)) == expected


@pytest.mark.parametrize(
    ("rules", "expected_crs", "expected"),
    [
        pytest.param(
            _RULE.format(rule_id="a", rule_type="endpoint_near_feature", config="{unexpected: 1}"),
            "EPSG:2180",
            (
                (
                    "invalid_layer_name",
                    "$.rules[0].config.line_layer",
                    "Rule layer must be non-empty text.",
                ),
                (
                    "missing_required_field",
                    "$.rules[0].config.line_layer",
                    "endpoint_near_feature config is missing line_layer.",
                ),
                (
                    "invalid_max_distance",
                    "$.rules[0].config.max_distance_m",
                    "endpoint_near_feature max_distance_m must be positive and finite.",
                ),
                (
                    "missing_required_field",
                    "$.rules[0].config.max_distance_m",
                    "endpoint_near_feature config is missing max_distance_m.",
                ),
                (
                    "invalid_layer_name",
                    "$.rules[0].config.target_layer",
                    "Rule layer must be non-empty text.",
                ),
                (
                    "missing_required_field",
                    "$.rules[0].config.target_layer",
                    "endpoint_near_feature config is missing target_layer.",
                ),
                (
                    "unknown_field",
                    "$.rules[0].config.unexpected",
                    "endpoint_near_feature config contains an unknown field.",
                ),
            ),
            id="endpoint_near_feature-missing-fields-are-also-invalid",
        ),
        pytest.param(
            _RULE.format(
                rule_id="a",
                rule_type="endpoint_near_feature",
                config="{line_layer: '', target_layer: " + "x" * 4097 + ", max_distance_m: 0}",
            ),
            "EPSG:2180",
            (
                (
                    "invalid_layer_name",
                    "$.rules[0].config.line_layer",
                    "Rule layer must be non-empty text.",
                ),
                (
                    "invalid_max_distance",
                    "$.rules[0].config.max_distance_m",
                    "endpoint_near_feature max_distance_m must be positive and finite.",
                ),
                (
                    "text_too_large",
                    "$.rules[0].config.target_layer",
                    "Validation Contract text exceeds the byte limit.",
                ),
            ),
            id="endpoint_near_feature-empty-layer-oversized-layer-and-zero-distance",
        ),
        pytest.param(
            _RULE.format(
                rule_id="a",
                rule_type="endpoint_near_feature",
                config="{line_layer: lines, target_layer: points, max_distance_m: .inf}",
            ),
            "EPSG:2180",
            (
                (
                    "invalid_max_distance",
                    "$.rules[0].config.max_distance_m",
                    "endpoint_near_feature max_distance_m must be positive and finite.",
                ),
            ),
            id="endpoint_near_feature-infinite-distance",
        ),
        pytest.param(
            _RULE.format(rule_id="a", rule_type="endpoint_near_feature", config="lines"),
            "EPSG:4326",
            (
                _INVALID_ENDPOINT_CRS,
                (
                    "invalid_rule_config",
                    "$.rules[0].config",
                    "Rule config must be a mapping.",
                ),
            ),
            id="endpoint_near_feature-needs-projected-crs-even-with-invalid-config",
        ),
        pytest.param(
            _LINES_SPATIALLY_USABLE
            + _POINTS_SPATIALLY_USABLE
            + _RULE.format(
                rule_id="near",
                rule_type="endpoint_near_feature",
                config="{line_layer: lines, target_layer: points, max_distance_m: 5}",
            )
            + _RULE.format(
                rule_id="nearer",
                rule_type="endpoint_near_feature",
                config="{line_layer: lines, target_layer: points, max_distance_m: 1}",
            ),
            "EPSG:2180",
            (
                (
                    "repeated_rule_selector",
                    "$.rules[10]",
                    "Only one Rule of this type may use the same exact selector.",
                ),
                (
                    "repeated_rule_selector",
                    "$.rules[11]",
                    "Only one Rule of this type may use the same exact selector.",
                ),
            ),
            id="endpoint_near_feature-repeated-selector",
        ),
        pytest.param(
            _LINES_SPATIALLY_USABLE
            + _RULE.format(
                rule_id="near",
                rule_type="endpoint_near_feature",
                config="{line_layer: lines, target_layer: points, max_distance_m: 5}",
            ),
            "EPSG:2180",
            (
                (
                    "missing_prerequisite_provider",
                    "$.rules[5]",
                    "No Rule provides the layer_present prerequisite for 'points'.",
                ),
                (
                    "missing_prerequisite_provider",
                    "$.rules[5]",
                    "No Rule provides the crs_matches prerequisite for 'points'.",
                ),
                (
                    "missing_prerequisite_provider",
                    "$.rules[5]",
                    "No Rule provides the geometry_usable prerequisite for 'points'.",
                ),
                (
                    "missing_prerequisite_provider",
                    "$.rules[5]",
                    "No Rule provides the geometry_valid prerequisite for 'points'.",
                ),
            ),
            id="endpoint_near_feature-requires-target-spatial-providers",
        ),
    ],
)
def test_endpoint_near_feature_diagnostics_keep_their_exact_wording(
    rules: str,
    expected_crs: str,
    expected: tuple[tuple[str, str, str], ...],
) -> None:
    assert _diagnostics(_contract(rules, expected_crs=expected_crs)) == expected


_INVALID_EXPECTED_TYPE = (
    "invalid_expected_type",
    "$.rules[0].config.expected_type",
    "field_types expected_type must be a schema-v1 logical scalar type.",
)
_INVALID_LAYER_NAME = (
    "invalid_layer_name",
    "$.rules[0].config.layer",
    "Rule layer must be non-empty text.",
)
_INVALID_NULL_POLICY = (
    "invalid_null_policy",
    "$.rules[0].config.null_policy",
    "unique_values null_policy must be reject or ignore.",
)
_INVALID_RULE_ID = (
    "invalid_rule_id",
    "$.rules[0].rule_id",
    "Rule rule_id must be lower_snake_case.",
)
_UNKNOWN_RULE_TYPE = (
    "unknown_rule_type",
    "$.rules[0].type",
    "Rule type must be one of the sealed Phase 01 built-in types.",
)


# Each contract also carries an unrelated diagnostic, which must still be reported
# alongside the rejected unhashable value.
@pytest.mark.parametrize(
    ("rules", "boundary", "expected"),
    [
        pytest.param(
            _RULE.format(
                rule_id="a",
                rule_type="field_types",
                config="{layer: '', field: line_id, expected_type: [string]}",
            ),
            "",
            (_INVALID_EXPECTED_TYPE, _INVALID_LAYER_NAME),
            id="expected_type-sequence",
        ),
        pytest.param(
            _RULE.format(
                rule_id="a",
                rule_type="field_types",
                config="{layer: '', field: line_id, expected_type: {string: 1}}",
            ),
            "",
            (_INVALID_EXPECTED_TYPE, _INVALID_LAYER_NAME),
            id="expected_type-mapping",
        ),
        pytest.param(
            _RULE.format(
                rule_id="a",
                rule_type="unique_values",
                config="{layer: '', field: line_id, null_policy: [reject]}",
            ),
            "",
            (_INVALID_LAYER_NAME, _INVALID_NULL_POLICY),
            id="null_policy-sequence",
        ),
        pytest.param(
            _RULE.format(
                rule_id="a",
                rule_type="unique_values",
                config="{layer: '', field: line_id, null_policy: {reject: 1}}",
            ),
            "",
            (_INVALID_LAYER_NAME, _INVALID_NULL_POLICY),
            id="null_policy-mapping",
        ),
        pytest.param(
            _RULE.format(rule_id="A", rule_type="[field_types]", config="{}"),
            "",
            (_INVALID_RULE_ID, _UNKNOWN_RULE_TYPE),
            id="rule-type-sequence",
        ),
        pytest.param(
            _RULE.format(rule_id="A", rule_type="{field_types: 1}", config="{}"),
            _BOUNDARY,
            (_INVALID_RULE_ID, _UNKNOWN_RULE_TYPE),
            id="rule-type-mapping-with-boundary",
        ),
        pytest.param(
            _RULE.format(rule_id="A", rule_type="[within_boundary]", config="{layer: lines}"),
            "",
            (_INVALID_RULE_ID, _UNKNOWN_RULE_TYPE),
            id="rule-type-sequence-does-not-need-a-boundary",
        ),
        pytest.param(
            _RULE.format(rule_id="A", rule_type="{within_boundary: 1}", config="{layer: lines}"),
            _BOUNDARY,
            (_INVALID_RULE_ID, _UNKNOWN_RULE_TYPE),
            id="rule-type-mapping-with-boundary-need",
        ),
    ],
)
def test_unhashable_choice_and_rule_type_values_are_contract_validation_failures(
    rules: str,
    boundary: str,
    expected: tuple[tuple[str, str, str], ...],
) -> None:
    assert _diagnostics(_contract(rules, boundary)) == expected


def _diagnostics(contract: bytes) -> tuple[tuple[object, object, object], ...]:
    with pytest.raises(ContractValidationError) as error:
        validate_through_core_and_cli(
            b"not a supported package yet",
            contract,
            resource_budget=ResourceBudget.phase01_local_v1(),
            execution_control=ExecutionControl(max_elapsed_seconds=5.0),
        )

    diagnostics = error.value.details["diagnostics"]
    assert isinstance(diagnostics, tuple)
    return tuple(
        (diagnostic["code"], diagnostic["path"], diagnostic["message"])
        for diagnostic in diagnostics
    )


def test_missing_boundary_contract_failure_is_byte_identical_to_its_golden(
    tmp_path: Path,
) -> None:
    contract = tmp_path / "contract.yml"
    contract.write_bytes(
        _contract(
            _RULE.format(
                rule_id="lines_in_range", rule_type="coordinate_range", config="{layer: lines}"
            ),
        )
    )

    cli = CliRunner().invoke(
        click_cli,
        ["validate", "-", "--contract", str(contract), "--error-format", "json"],
        input=b"not a supported package yet",
    )

    assert cli.exit_code == 3
    assert cli.stdout_bytes == b""
    assert cli.stderr_bytes == (
        b'{"cli_error_schema_version":1,"exit_code":3,'
        b'"kind":"contract_validation_failure","code":"contract_validation_failed",'
        b'"message":"Validation Contract is structurally or semantically invalid.",'
        b'"suggested_action":"Correct the Validation Contract.",'
        b'"details":{"schema_version":1,"diagnostics":[{"code":"missing_boundary",'
        b'"path":"$.boundary",'
        b'"message":"Boundary is required by coordinate_range and within_boundary Rules."}]}}\n'
    )
