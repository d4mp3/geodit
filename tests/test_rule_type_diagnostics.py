from __future__ import annotations

import pytest

from conformance_surfaces import validate_through_core_and_cli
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


def _contract(rules: str) -> bytes:
    return (
        "schema_version: 1\n"
        "contract_id: phase01-reference\n"
        "contract_version: 1.0.0\n"
        "expected_crs: EPSG:2180\n"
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
    ],
)
def test_rule_type_diagnostics_keep_their_exact_wording(
    rules: str,
    expected: tuple[tuple[str, str, str], ...],
) -> None:
    with pytest.raises(ContractValidationError) as error:
        validate_through_core_and_cli(
            b"not a supported package yet",
            _contract(rules),
            resource_budget=ResourceBudget.phase01_local_v1(),
            execution_control=ExecutionControl(max_elapsed_seconds=5.0),
        )

    diagnostics = error.value.details["diagnostics"]
    assert isinstance(diagnostics, tuple)
    assert (
        tuple(
            (diagnostic["code"], diagnostic["path"], diagnostic["message"])
            for diagnostic in diagnostics
        )
        == expected
    )
