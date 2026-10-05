from __future__ import annotations

from geolint_core import RuleOutcomeStatus, Severity, Verdict
from geolint_core._dataset import _Dataset, _LogicalType, build_dataset, build_field, build_layer
from support.contracts import contract, rule
from support.validation import evaluate


def _dataset_with_layer(name: str, *field_names: str) -> _Dataset:
    return build_dataset(
        build_layer(
            name,
            fields=[
                build_field(field, _LogicalType.STRING, [f"value-{index}"])
                for index, field in enumerate(field_names)
            ],
        )
    )


def _lines_required() -> str:
    return rule(
        "lines_required",
        "required_layers",
        "{layers: [lines]}",
        suggested_action="Add the lines layer.",
    )


def test_required_columns_match_exact_names_and_report_each_missing_field_deterministically() -> (
    None
):
    dataset = _dataset_with_layer("lines", "Line_ID", "unlisted_extra")
    contract_bytes = contract(
        rule(
            "line_columns_required",
            "required_columns",
            "{layer: lines, columns: [status, Line_ID, line_id]}",
            suggested_action="Add the missing line column.",
        ),
        _lines_required(),
    )

    first = evaluate(dataset, contract_bytes)
    second = evaluate(dataset, contract_bytes)

    assert first == second
    assert first.verdict is Verdict.FAIL
    assert tuple(outcome.status for outcome in first.rule_outcomes) == (
        RuleOutcomeStatus.COMPLETED,
        RuleOutcomeStatus.COMPLETED,
    )
    assert tuple(outcome.finding_count for outcome in first.rule_outcomes) == (2, 0)
    assert tuple(finding.finding_id for finding in first.findings) == ("F000001", "F000002")
    assert tuple(finding.severity for finding in first.findings) == (
        Severity.ERROR,
        Severity.ERROR,
    )
    assert tuple(finding.target for finding in first.findings) == (
        {"kind": "field", "layer": "lines", "field": "line_id"},
        {"kind": "field", "layer": "lines", "field": "status"},
    )
    assert tuple(finding.details for finding in first.findings) == (
        {"layer": "lines", "field": "line_id"},
        {"layer": "lines", "field": "status"},
    )
    assert tuple(finding.message for finding in first.findings) == (
        "Required column 'line_id' is missing from layer 'lines'.",
        "Required column 'status' is missing from layer 'lines'.",
    )
    assert all(
        finding.suggested_action == "Add the missing line column." for finding in first.findings
    )


def test_non_blocking_required_columns_pass_with_a_finding_and_allow_extra_fields() -> None:
    contract_bytes = contract(
        rule(
            "line_columns_required",
            "required_columns",
            "{layer: lines, columns: [line_id, status]}",
            severity="warning",
            suggested_action="Add the missing line column.",
        ),
        _lines_required(),
    )

    result = evaluate(_dataset_with_layer("lines", "line_id", " extra "), contract_bytes)

    assert result.verdict is Verdict.PASS
    assert tuple(finding.target for finding in result.findings) == (
        {"kind": "field", "layer": "lines", "field": "status"},
    )
    assert result.findings[0].severity is Severity.WARNING
    assert tuple(outcome.finding_count for outcome in result.rule_outcomes) == (1, 0)


def test_required_columns_complete_without_findings_when_all_exact_fields_exist() -> None:
    contract_bytes = contract(
        rule(
            "line_columns_required",
            "required_columns",
            "{layer: lines, columns: [line_id]}",
            suggested_action="Add the missing line column.",
        ),
        _lines_required(),
    )

    result = evaluate(_dataset_with_layer("lines", "line_id", "unlisted_extra"), contract_bytes)

    assert result.verdict is Verdict.PASS
    assert result.findings == ()
    assert result.rule_outcomes[0].status is RuleOutcomeStatus.COMPLETED
    assert result.rule_outcomes[0].finding_count == 0


def test_required_columns_is_not_evaluated_when_its_provider_layer_is_unavailable() -> None:
    contract_bytes = contract(
        rule(
            "line_columns_required",
            "required_columns",
            "{layer: lines, columns: [line_id]}",
            suggested_action="Add line_id.",
        ),
        _lines_required(),
    )

    result = evaluate(_dataset_with_layer("points", "point_id"), contract_bytes)

    assert tuple(finding.rule_id for finding in result.findings) == ("lines_required",)
    assert result.rule_outcomes[0].status is RuleOutcomeStatus.NOT_EVALUATED
    assert result.rule_outcomes[0].root_blocking_finding_ids == ("F000001",)
    assert result.rule_outcomes[1].status is RuleOutcomeStatus.COMPLETED


def test_missing_column_is_the_root_finding_for_a_dependent_field_rule() -> None:
    contract_bytes = contract(
        rule(
            "line_id_type",
            "field_types",
            "{layer: lines, field: line_id, expected_type: string}",
            suggested_action="Store line_id as text.",
        ),
        rule(
            "line_columns_required",
            "required_columns",
            "{layer: lines, columns: [line_id]}",
            suggested_action="Add line_id.",
        ),
        _lines_required(),
    )

    result = evaluate(_dataset_with_layer("lines", "other"), contract_bytes)

    assert tuple(finding.rule_id for finding in result.findings) == ("line_columns_required",)
    assert result.rule_outcomes[0].status is RuleOutcomeStatus.NOT_EVALUATED
    assert result.rule_outcomes[0].root_blocking_finding_ids == ("F000001",)
    assert result.rule_outcomes[1].status is RuleOutcomeStatus.COMPLETED
    assert result.rule_outcomes[1].finding_count == 1
