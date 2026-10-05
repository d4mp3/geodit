from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from geolint_cli.main import click_cli as cli
from geolint_core import RuleOutcomeStatus, Severity, Verdict
from support.contracts import contract, rule
from support.dataset_artifacts import Layer, geopackage
from support.validation import validate


def _layer(name: str, *field_names: str) -> Layer:
    return Layer(name, {field: [f"value-{index}"] for index, field in enumerate(field_names)})


def test_required_columns_match_exact_names_and_report_each_missing_field_deterministically(
    tmp_path: Path,
) -> None:
    package_bytes = geopackage(
        tmp_path / "source.gpkg", _layer("lines", "Line_ID", "unlisted_extra")
    )
    contract_bytes = contract(
        rule(
            "line_columns_required",
            "required_columns",
            "{layer: lines, columns: [status, Line_ID, line_id]}",
            suggested_action="Add the missing line column.",
        ),
        rule(
            "lines_required",
            "required_layers",
            "{layers: [lines]}",
            suggested_action="Add the lines layer.",
        ),
    )

    first = validate(package_bytes, contract_bytes)
    second = validate(package_bytes, contract_bytes)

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


def test_non_blocking_required_columns_pass_with_a_finding_and_allow_extra_fields(
    tmp_path: Path,
) -> None:
    package_bytes = geopackage(tmp_path / "source.gpkg", _layer("lines", "line_id", " extra "))
    contract_bytes = contract(
        rule(
            "line_columns_required",
            "required_columns",
            "{layer: lines, columns: [line_id, status]}",
            severity="warning",
            suggested_action="Add the missing line column.",
        ),
        rule(
            "lines_required",
            "required_layers",
            "{layers: [lines]}",
            suggested_action="Add the lines layer.",
        ),
    )

    result = validate(package_bytes, contract_bytes)

    assert result.verdict is Verdict.PASS
    assert tuple(finding.target for finding in result.findings) == (
        {"kind": "field", "layer": "lines", "field": "status"},
    )
    assert result.findings[0].severity is Severity.WARNING
    assert tuple(outcome.finding_count for outcome in result.rule_outcomes) == (1, 0)


def test_required_columns_complete_without_findings_when_all_exact_fields_exist(
    tmp_path: Path,
) -> None:
    package_bytes = geopackage(
        tmp_path / "source.gpkg", _layer("lines", "line_id", "unlisted_extra")
    )
    contract_bytes = contract(
        rule(
            "line_columns_required",
            "required_columns",
            "{layer: lines, columns: [line_id]}",
            suggested_action="Add the missing line column.",
        ),
        rule(
            "lines_required",
            "required_layers",
            "{layers: [lines]}",
            suggested_action="Add the lines layer.",
        ),
    )

    result = validate(package_bytes, contract_bytes)

    assert result.verdict is Verdict.PASS
    assert result.findings == ()
    assert result.rule_outcomes[0].status is RuleOutcomeStatus.COMPLETED
    assert result.rule_outcomes[0].finding_count == 0


def test_required_columns_is_not_evaluated_when_its_provider_layer_is_unavailable(
    tmp_path: Path,
) -> None:
    package_bytes = geopackage(tmp_path / "source.gpkg", _layer("points", "point_id"))
    contract_bytes = contract(
        rule(
            "line_columns_required",
            "required_columns",
            "{layer: lines, columns: [line_id]}",
            suggested_action="Add line_id.",
        ),
        rule(
            "lines_required", "required_layers", "{layers: [lines]}", suggested_action="Add lines."
        ),
    )

    result = validate(package_bytes, contract_bytes)

    assert tuple(finding.rule_id for finding in result.findings) == ("lines_required",)
    assert result.rule_outcomes[0].status is RuleOutcomeStatus.NOT_EVALUATED
    assert result.rule_outcomes[0].root_blocking_finding_ids == ("F000001",)
    assert result.rule_outcomes[1].status is RuleOutcomeStatus.COMPLETED


def test_missing_column_is_the_root_finding_for_a_dependent_field_rule(
    tmp_path: Path,
) -> None:
    package_bytes = geopackage(tmp_path / "source.gpkg", _layer("lines", "other"))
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
        rule(
            "lines_required", "required_layers", "{layers: [lines]}", suggested_action="Add lines."
        ),
    )

    result = validate(package_bytes, contract_bytes)

    assert tuple(finding.rule_id for finding in result.findings) == ("line_columns_required",)
    assert result.rule_outcomes[0].status is RuleOutcomeStatus.NOT_EVALUATED
    assert result.rule_outcomes[0].root_blocking_finding_ids == ("F000001",)
    assert result.rule_outcomes[1].status is RuleOutcomeStatus.COMPLETED
    assert result.rule_outcomes[1].finding_count == 1


def test_cli_reports_missing_required_columns_as_a_completed_fail(tmp_path: Path) -> None:
    delivery_path = tmp_path / "source.gpkg"
    contract_path = tmp_path / "contract.yml"
    geopackage(delivery_path, _layer("lines", "other"))
    contract_path.write_bytes(
        contract(
            rule(
                "line_columns_required",
                "required_columns",
                "{layer: lines, columns: [line_id]}",
                suggested_action="Add line_id.",
            ),
            rule(
                "lines_required",
                "required_layers",
                "{layers: [lines]}",
                suggested_action="Add lines.",
            ),
        )
    )

    cli_result = CliRunner().invoke(
        cli,
        ["validate", str(delivery_path), "--contract", str(contract_path)],
    )

    document = json.loads(cli_result.stdout_bytes)
    assert cli_result.exit_code == 1
    assert document["verdict"] == "fail"
    assert document["findings"] == [
        {
            "details": {"field": "line_id", "layer": "lines"},
            "diagnostic_geometry": None,
            "finding_id": "F000001",
            "message": "Required column 'line_id' is missing from layer 'lines'.",
            "rule_id": "line_columns_required",
            "severity": "error",
            "suggested_action": "Add line_id.",
            "target": {"field": "line_id", "kind": "field", "layer": "lines"},
        }
    ]


def test_cli_passes_when_all_required_columns_exist(tmp_path: Path) -> None:
    delivery_path = tmp_path / "source.gpkg"
    contract_path = tmp_path / "contract.yml"
    geopackage(delivery_path, _layer("lines", "line_id", "unlisted_extra"))
    contract_path.write_bytes(
        contract(
            rule(
                "line_columns_required",
                "required_columns",
                "{layer: lines, columns: [line_id]}",
                suggested_action="Add line_id.",
            ),
            rule(
                "lines_required",
                "required_layers",
                "{layers: [lines]}",
                suggested_action="Add lines.",
            ),
        )
    )

    cli_result = CliRunner().invoke(
        cli,
        ["validate", str(delivery_path), "--contract", str(contract_path)],
    )

    document = json.loads(cli_result.stdout_bytes)
    assert cli_result.exit_code == 0
    assert document["verdict"] == "pass"
    assert document["findings"] == []
    assert document["rule_outcomes"][0]["status"] == "completed"


def test_cli_marks_required_columns_not_evaluated_for_an_unavailable_layer(
    tmp_path: Path,
) -> None:
    delivery_path = tmp_path / "source.gpkg"
    contract_path = tmp_path / "contract.yml"
    geopackage(delivery_path, _layer("points", "point_id"))
    contract_path.write_bytes(
        contract(
            rule(
                "line_columns_required",
                "required_columns",
                "{layer: lines, columns: [line_id]}",
                suggested_action="Add line_id.",
            ),
            rule(
                "lines_required",
                "required_layers",
                "{layers: [lines]}",
                suggested_action="Add lines.",
            ),
        )
    )

    cli_result = CliRunner().invoke(
        cli,
        ["validate", str(delivery_path), "--contract", str(contract_path)],
    )

    document = json.loads(cli_result.stdout_bytes)
    assert cli_result.exit_code == 1
    assert document["findings"][0]["rule_id"] == "lines_required"
    assert document["rule_outcomes"][0]["status"] == "not_evaluated"
    assert document["rule_outcomes"][0]["root_blocking_finding_ids"] == ["F000001"]
