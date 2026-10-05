from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner

from geolint_cli.main import click_cli
from geolint_core import ContractValidationError, load_validation_contract
from support.contracts import contract, rule

_LINES_REQUIRED = rule("lines_required", "required_layers", "{layers: [lines]}")
_LINE_ID_REQUIRED = rule(
    "line_id_required", "required_columns", "{layer: lines, columns: [line_id]}"
)
_LINES_SPATIALLY_USABLE = (
    _LINES_REQUIRED
    + rule("lines_crs", "crs_present", "{layer: lines}")
    + rule("lines_crs_matches", "crs_matches", "{layer: lines}")
    + rule("lines_not_empty", "geometry_not_empty", "{layer: lines}")
    + rule("lines_valid", "geometry_valid", "{layer: lines}")
)
_POINTS_SPATIALLY_USABLE = (
    rule("points_required", "required_layers", "{layers: [points]}")
    + rule("points_crs", "crs_present", "{layer: points}")
    + rule("points_crs_matches", "crs_matches", "{layer: points}")
    + rule("points_not_empty", "geometry_not_empty", "{layer: points}")
    + rule("points_valid", "geometry_valid", "{layer: points}")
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
_BOUNDARY = "{bbox: [0, 0, 10, 10]}"


@pytest.mark.parametrize(
    ("rules", "expected"),
    [
        pytest.param(
            rule("a", "required_layers", "{unexpected: 1}"),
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
            rule("a", "required_layers", "{layers: lines}"),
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
            rule("a", "required_layers", "{layers: [lines, 1, lines]}"),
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
            rule("a", "required_columns", "{unexpected: 1}"),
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
            + rule("b", "required_columns", "{layer: lines, columns: [line_id, '', line_id]}"),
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
            rule("a", "field_types", "{}"),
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
            + rule(
                "c",
                "field_types",
                "{layer: lines, field: line_id, expected_type: " + "x" * 4097 + "}",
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
            + rule("c", "field_types", "{layer: lines, field: line_id, expected_type: string}")
            + rule("d", "field_types", "{layer: lines, field: line_id, expected_type: integer}"),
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
            _LINES_REQUIRED + rule("b", "required_layers", "{layers: [points, lines]}"),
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
            rule("a", "crs_present", "{unexpected: 1}"),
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
            rule("a", "crs_matches", "{layer: '', extra: 1}"),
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
            + rule("b", "crs_present", "{layer: lines}")
            + rule("c", "crs_present", "{layer: lines}"),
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
            _LINES_REQUIRED + rule("b", "crs_matches", "{layer: lines}"),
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
            rule("a", "geometry_not_empty", "{unexpected: 1}"),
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
            rule("a", "geometry_valid", "{layer: '', extra: 1}"),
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
            _LINES_REQUIRED + rule("b", "geometry_valid", "{layer: lines}"),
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
            + rule("b", "geometry_not_empty", "{layer: lines}")
            + rule("c", "geometry_not_empty", "{layer: lines}"),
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
            rule("a", "coordinate_range", "{}"),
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
            rule("a", "within_boundary", "lines"),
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
            rule("a", "unique_values", "{unexpected: 1}"),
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
            + rule(
                "c", "unique_values", "{layer: lines, field: '', null_policy: " + "x" * 4097 + "}"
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
            + rule("c", "unique_values", "{layer: lines, field: line_id, null_policy: reject}")
            + rule("d", "unique_values", "{layer: lines, field: line_id, null_policy: ignore}"),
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
            + rule("b", "unique_values", "{layer: lines, field: line_id, null_policy: reject}"),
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
    assert _diagnostics(contract(rules)) == expected


@pytest.mark.parametrize(
    ("rules", "expected"),
    [
        pytest.param(
            _LINES_SPATIALLY_USABLE
            + rule("f", "within_boundary", "{layer: lines}")
            + rule("g", "within_boundary", "{layer: lines}"),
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
            _LINES_REQUIRED + rule("b", "coordinate_range", "{layer: lines}"),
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
    assert _diagnostics(contract(rules, boundary=_BOUNDARY)) == expected


@pytest.mark.parametrize(
    ("rules", "expected_crs", "expected"),
    [
        pytest.param(
            rule("a", "endpoint_near_feature", "{unexpected: 1}"),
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
            rule(
                "a",
                "endpoint_near_feature",
                "{line_layer: '', target_layer: " + "x" * 4097 + ", max_distance_m: 0}",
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
            rule(
                "a",
                "endpoint_near_feature",
                "{line_layer: lines, target_layer: points, max_distance_m: .inf}",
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
            rule("a", "endpoint_near_feature", "lines"),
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
            + rule(
                "near",
                "endpoint_near_feature",
                "{line_layer: lines, target_layer: points, max_distance_m: 5}",
            )
            + rule(
                "nearer",
                "endpoint_near_feature",
                "{line_layer: lines, target_layer: points, max_distance_m: 1}",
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
            + rule(
                "near",
                "endpoint_near_feature",
                "{line_layer: lines, target_layer: points, max_distance_m: 5}",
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
    assert _diagnostics(contract(rules, expected_crs=expected_crs)) == expected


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
            rule("a", "field_types", "{layer: '', field: line_id, expected_type: [string]}"),
            None,
            (_INVALID_EXPECTED_TYPE, _INVALID_LAYER_NAME),
            id="expected_type-sequence",
        ),
        pytest.param(
            rule("a", "field_types", "{layer: '', field: line_id, expected_type: {string: 1}}"),
            None,
            (_INVALID_EXPECTED_TYPE, _INVALID_LAYER_NAME),
            id="expected_type-mapping",
        ),
        pytest.param(
            rule("a", "unique_values", "{layer: '', field: line_id, null_policy: [reject]}"),
            None,
            (_INVALID_LAYER_NAME, _INVALID_NULL_POLICY),
            id="null_policy-sequence",
        ),
        pytest.param(
            rule("a", "unique_values", "{layer: '', field: line_id, null_policy: {reject: 1}}"),
            None,
            (_INVALID_LAYER_NAME, _INVALID_NULL_POLICY),
            id="null_policy-mapping",
        ),
        pytest.param(
            rule("A", "[field_types]", "{}"),
            None,
            (_INVALID_RULE_ID, _UNKNOWN_RULE_TYPE),
            id="rule-type-sequence",
        ),
        pytest.param(
            rule("A", "{field_types: 1}", "{}"),
            _BOUNDARY,
            (_INVALID_RULE_ID, _UNKNOWN_RULE_TYPE),
            id="rule-type-mapping-with-boundary",
        ),
        pytest.param(
            rule("A", "[within_boundary]", "{layer: lines}"),
            None,
            (_INVALID_RULE_ID, _UNKNOWN_RULE_TYPE),
            id="rule-type-sequence-does-not-need-a-boundary",
        ),
        pytest.param(
            rule("A", "{within_boundary: 1}", "{layer: lines}"),
            _BOUNDARY,
            (_INVALID_RULE_ID, _UNKNOWN_RULE_TYPE),
            id="rule-type-mapping-with-boundary-need",
        ),
    ],
)
def test_unhashable_choice_and_rule_type_values_are_contract_validation_failures(
    rules: str,
    boundary: str | None,
    expected: tuple[tuple[str, str, str], ...],
) -> None:
    assert _diagnostics(contract(rules, boundary=boundary)) == expected


def _diagnostics(source: bytes) -> tuple[tuple[object, object, object], ...]:
    with pytest.raises(ContractValidationError) as error:
        load_validation_contract(source)

    diagnostics = error.value.details["diagnostics"]
    assert isinstance(diagnostics, tuple)
    return tuple(
        (diagnostic["code"], diagnostic["path"], diagnostic["message"])
        for diagnostic in diagnostics
    )


def test_missing_boundary_contract_failure_is_byte_identical_to_its_golden(
    tmp_path: Path,
) -> None:
    contract_path = tmp_path / "contract.yml"
    contract_path.write_bytes(
        contract(rule("lines_in_range", "coordinate_range", "{layer: lines}"))
    )

    cli = CliRunner().invoke(
        click_cli,
        ["validate", "-", "--contract", str(contract_path), "--error-format", "json"],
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
