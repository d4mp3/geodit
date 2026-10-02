from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import numpy as np
import pyogrio.raw
import pytest
from click.testing import CliRunner

from geolint_cli.main import click_cli as cli
from geolint_core import (
    ContractValidationError,
    ExecutionControl,
    ResourceBudget,
    RuleOutcomeStatus,
    Severity,
    TechnicalFailure,
    ValidationResult,
    Verdict,
    validate_delivery_package,
)
from gpkg_schema import declare_json_column


def _geopackage_bytes(path: Path) -> bytes:
    pyogrio.raw.write(
        path,
        None,
        [
            np.asarray([True, False], dtype=np.bool_),
            np.asarray([1, 2], dtype=np.int32),
            np.asarray([1, 2], dtype=np.int64),
            np.asarray([1.5, 2.5], dtype=np.float32),
            np.asarray([1.5, 2.5], dtype=np.float64),
            np.asarray(["1", "2"], dtype=object),
            np.asarray(["2026-01-02", "2026-01-03"], dtype="datetime64[D]"),
            np.asarray(
                ["2026-01-02T03:04:05", "2026-01-03T04:05:06"],
                dtype="datetime64[s]",
            ),
        ],
        [
            "boolean_value",
            "integer_32_value",
            "integer_64_value",
            "real_32_value",
            "real_64_value",
            "string_value",
            "date_value",
            "datetime_value",
        ],
        field_mask=[np.asarray([False, True]), None, None, None, None, None, None, None],
        layer="records",
        driver="GPKG",
    )
    with sqlite3.connect(path) as connection:
        connection.execute('ALTER TABLE "records" ADD COLUMN "binary_value" BLOB')
        connection.execute(
            'UPDATE "records" SET "binary_value" = ? WHERE "fid" = 1',
            (b"\x00\xff",),
        )
    return path.read_bytes()


def _contract_bytes(rules: str) -> bytes:
    return f"""\
schema_version: 1
contract_id: phase01-reference
contract_version: 1.0.0
expected_crs: EPSG:2180
rules:
{rules}
""".encode()


def _field_type_contract(*, field: str, expected_type: str) -> bytes:
    return _contract_bytes(
        f"""\
  - rule_id: selected_field_type
    type: field_types
    severity: error
    suggested_action: Store the field with the declared type.
    config: {{layer: records, field: {field}, expected_type: {expected_type}}}
  - rule_id: selected_field_required
    type: required_columns
    severity: error
    suggested_action: Add the selected field.
    config: {{layer: records, columns: [{field}]}}
  - rule_id: records_required
    type: required_layers
    severity: error
    suggested_action: Add records.
    config: {{layers: [records]}}
"""
    )


def _validate(package_bytes: bytes, contract_bytes: bytes) -> ValidationResult:
    return validate_delivery_package(
        package_bytes,
        contract_bytes,
        resource_budget=ResourceBudget.phase01_local_v1(),
        execution_control=ExecutionControl(max_elapsed_seconds=1.0),
    )


@pytest.mark.parametrize(
    ("field", "expected_type"),
    [
        ("boolean_value", "boolean"),
        ("integer_32_value", "integer"),
        ("integer_64_value", "integer"),
        ("real_32_value", "real"),
        ("real_64_value", "real"),
        ("string_value", "string"),
        ("date_value", "date"),
        ("datetime_value", "datetime"),
        ("binary_value", "binary"),
    ],
)
def test_field_types_accept_canonical_source_type_and_subtype_pairs(
    tmp_path: Path,
    field: str,
    expected_type: str,
) -> None:
    package_bytes = _geopackage_bytes(tmp_path / "source.gpkg")

    result = _validate(
        package_bytes,
        _field_type_contract(field=field, expected_type=expected_type),
    )

    assert result.verdict is Verdict.PASS
    assert result.findings == ()
    assert result.rule_outcomes[0].status is RuleOutcomeStatus.COMPLETED
    assert result.rule_outcomes[0].finding_count == 0


def test_field_type_mismatch_produces_one_field_finding_despite_null_values(
    tmp_path: Path,
) -> None:
    package_bytes = _geopackage_bytes(tmp_path / "source.gpkg")
    contract_bytes = _field_type_contract(
        field="boolean_value",
        expected_type="integer",
    )

    first = _validate(package_bytes, contract_bytes)
    second = _validate(package_bytes, contract_bytes)

    assert first == second
    assert first.verdict is Verdict.FAIL
    assert len(first.findings) == 1
    assert first.findings[0].finding_id == "F000001"
    assert first.findings[0].severity is Severity.ERROR
    assert first.findings[0].target == {
        "kind": "field",
        "layer": "records",
        "field": "boolean_value",
    }
    assert first.findings[0].details == {
        "layer": "records",
        "field": "boolean_value",
        "expected_type": "integer",
        "actual_ogr_type": "OFTInteger",
        "actual_ogr_subtype": "OFSTBoolean",
    }
    assert first.findings[0].message == (
        "Field 'boolean_value' in layer 'records' has source type "
        "'OFTInteger/OFSTBoolean', not expected logical type 'integer'."
    )
    assert first.findings[0].suggested_action == "Store the field with the declared type."
    assert first.rule_outcomes[0].status is RuleOutcomeStatus.COMPLETED
    assert first.rule_outcomes[0].finding_count == 1


@pytest.mark.parametrize(
    "expected_type",
    ["boolean", "integer", "real", "string", "date", "time", "datetime", "binary"],
)
def test_schema_v1_accepts_the_closed_field_type_vocabulary(
    expected_type: str,
) -> None:
    with pytest.raises(TechnicalFailure):
        _validate(
            b"unsupported package",
            _field_type_contract(field="value", expected_type=expected_type),
        )


@pytest.mark.parametrize("expected_type", ["uuid", "json", "list"])
def test_schema_v1_rejects_unsupported_field_type_vocabulary(expected_type: str) -> None:
    with pytest.raises(ContractValidationError) as error:
        _validate(
            b"unsupported package",
            _field_type_contract(field="value", expected_type=expected_type),
        )

    diagnostics = error.value.details["diagnostics"]
    assert isinstance(diagnostics, tuple)
    assert {diagnostic["code"] for diagnostic in diagnostics} >= {"invalid_expected_type"}


def test_field_types_do_not_coerce_numeric_text_to_integer(tmp_path: Path) -> None:
    result = _validate(
        _geopackage_bytes(tmp_path / "source.gpkg"),
        _field_type_contract(field="string_value", expected_type="integer"),
    )

    assert result.verdict is Verdict.FAIL
    assert len(result.findings) == 1
    assert result.findings[0].details["actual_ogr_type"] == "OFTString"
    assert result.findings[0].details["expected_type"] == "integer"


def test_json_text_is_not_the_string_logical_type(tmp_path: Path) -> None:
    package_path = tmp_path / "source.gpkg"
    _geopackage_bytes(package_path)
    with sqlite3.connect(package_path) as connection:
        connection.execute('ALTER TABLE "records" ADD COLUMN "json_value" TEXT')
    declare_json_column(package_path, "records", "json_value")

    result = _validate(
        package_path.read_bytes(),
        _field_type_contract(field="json_value", expected_type="string"),
    )

    assert result.verdict is Verdict.FAIL
    assert len(result.findings) == 1
    assert result.findings[0].details == {
        "layer": "records",
        "field": "json_value",
        "expected_type": "string",
        "actual_ogr_type": "OFTString",
        "actual_ogr_subtype": "OFSTJSON",
    }
    assert result.findings[0].message == (
        "Field 'json_value' in layer 'records' has source type "
        "'OFTString/OFSTJSON', not expected logical type 'string'."
    )


def test_cli_reports_a_field_type_mismatch_as_a_completed_fail(tmp_path: Path) -> None:
    delivery_path = tmp_path / "source.gpkg"
    contract_path = tmp_path / "contract.yml"
    _geopackage_bytes(delivery_path)
    contract_path.write_bytes(_field_type_contract(field="boolean_value", expected_type="integer"))

    cli_result = CliRunner().invoke(
        cli,
        ["validate", str(delivery_path), "--contract", str(contract_path)],
    )

    document = json.loads(cli_result.stdout_bytes)
    assert cli_result.exit_code == 1
    assert document["verdict"] == "fail"
    assert document["findings"] == [
        {
            "details": {
                "actual_ogr_subtype": "OFSTBoolean",
                "actual_ogr_type": "OFTInteger",
                "expected_type": "integer",
                "field": "boolean_value",
                "layer": "records",
            },
            "diagnostic_geometry": None,
            "finding_id": "F000001",
            "message": (
                "Field 'boolean_value' in layer 'records' has source type "
                "'OFTInteger/OFSTBoolean', not expected logical type 'integer'."
            ),
            "rule_id": "selected_field_type",
            "severity": "error",
            "suggested_action": "Store the field with the declared type.",
            "target": {
                "field": "boolean_value",
                "kind": "field",
                "layer": "records",
            },
        }
    ]
