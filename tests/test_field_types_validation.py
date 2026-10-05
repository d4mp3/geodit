from __future__ import annotations

from collections.abc import Sequence

import pytest

from geolint_core import (
    ContractValidationError,
    FieldTarget,
    RuleOutcomeStatus,
    Severity,
    SourceType,
    Verdict,
    load_validation_contract,
)
from geolint_core._dataset import (
    _Dataset,
    _FieldValue,
    _LogicalType,
    build_dataset,
    build_field,
    build_layer,
)
from support.contracts import contract, rule
from support.validation import evaluate


def _records(
    field: str,
    logical_type: _LogicalType | None,
    values: Sequence[_FieldValue | None],
    source_type: tuple[str, str | None] | None = None,
) -> _Dataset:
    return build_dataset(
        build_layer(
            "records",
            fields=[
                build_field(
                    field,
                    logical_type,
                    values,
                    source_type=None if source_type is None else SourceType(*source_type),
                )
            ],
        )
    )


def _field_type_contract(*, field: str, expected_type: str) -> bytes:
    return contract(
        rule(
            "selected_field_type",
            "field_types",
            f"{{layer: records, field: {field}, expected_type: {expected_type}}}",
            suggested_action="Store the field with the declared type.",
        ),
        rule(
            "selected_field_required",
            "required_columns",
            f"{{layer: records, columns: [{field}]}}",
            suggested_action="Add the selected field.",
        ),
        rule(
            "records_required",
            "required_layers",
            "{layers: [records]}",
            suggested_action="Add records.",
        ),
    )


@pytest.mark.parametrize(
    ("logical_type", "value"),
    [
        (_LogicalType.BOOLEAN, True),
        (_LogicalType.INTEGER, 1),
        (_LogicalType.REAL, 1.5),
        (_LogicalType.STRING, "1"),
        (_LogicalType.DATE, "2026-01-02"),
        (_LogicalType.TIME, "03:04:05.000"),
        (_LogicalType.DATETIME, "2026-01-02T03:04:05.000"),
        (_LogicalType.BINARY, b"\x00\xff"),
    ],
)
def test_field_types_accept_a_field_of_the_expected_logical_type(
    logical_type: _LogicalType, value: _FieldValue
) -> None:
    result = evaluate(
        _records("value", logical_type, [value, None]),
        _field_type_contract(field="value", expected_type=logical_type),
    )

    assert result.verdict is Verdict.PASS
    assert result.findings == ()
    assert result.rule_outcomes[0].status is RuleOutcomeStatus.COMPLETED
    assert result.rule_outcomes[0].finding_count == 0


def test_field_type_mismatch_produces_one_field_finding_despite_null_values() -> None:
    dataset = _records(
        "boolean_value",
        _LogicalType.BOOLEAN,
        [True, None],
        source_type=("OFTInteger", "OFSTBoolean"),
    )
    contract_bytes = _field_type_contract(field="boolean_value", expected_type="integer")

    first = evaluate(dataset, contract_bytes)
    second = evaluate(dataset, contract_bytes)

    assert first == second
    assert first.verdict is Verdict.FAIL
    assert len(first.findings) == 1
    assert first.findings[0].finding_id == "F000001"
    assert first.findings[0].severity is Severity.ERROR
    assert first.findings[0].target == FieldTarget("records", "boolean_value")
    assert first.findings[0].details == {
        "layer": "records",
        "field": "boolean_value",
        "expected_type": "integer",
        "actual_type": "boolean",
        "actual_source_type": SourceType("OFTInteger", "OFSTBoolean"),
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
def test_schema_v1_accepts_the_closed_field_type_vocabulary(expected_type: str) -> None:
    load_validation_contract(_field_type_contract(field="value", expected_type=expected_type))


@pytest.mark.parametrize("expected_type", ["uuid", "json", "list"])
def test_schema_v1_rejects_unsupported_field_type_vocabulary(expected_type: str) -> None:
    with pytest.raises(ContractValidationError) as error:
        load_validation_contract(_field_type_contract(field="value", expected_type=expected_type))

    diagnostics = error.value.details["diagnostics"]
    assert isinstance(diagnostics, tuple)
    assert {diagnostic["code"] for diagnostic in diagnostics} >= {"invalid_expected_type"}


def test_field_types_do_not_coerce_numeric_text_to_integer() -> None:
    result = evaluate(
        _records(
            "string_value", _LogicalType.STRING, ["1", "2"], source_type=("OFTString", "OFSTNone")
        ),
        _field_type_contract(field="string_value", expected_type="integer"),
    )

    assert result.verdict is Verdict.FAIL
    assert len(result.findings) == 1
    assert result.findings[0].details["actual_source_type"] == SourceType("OFTString", "OFSTNone")
    assert result.findings[0].details["expected_type"] == "integer"
    assert result.findings[0].details["actual_type"] == "string"


def test_json_text_is_not_the_string_logical_type() -> None:
    result = evaluate(
        _records(
            "json_value",
            _LogicalType.JSON,
            ['{"a":1}', None],
            source_type=("OFTString", "OFSTJSON"),
        ),
        _field_type_contract(field="json_value", expected_type="string"),
    )

    assert result.verdict is Verdict.FAIL
    assert len(result.findings) == 1
    assert result.findings[0].details == {
        "layer": "records",
        "field": "json_value",
        "expected_type": "string",
        "actual_type": "json",
        "actual_source_type": SourceType("OFTString", "OFSTJSON"),
    }
    assert result.findings[0].message == (
        "Field 'json_value' in layer 'records' has source type "
        "'OFTString/OFSTJSON', not expected logical type 'string'."
    )


def test_a_field_without_a_logical_type_reports_no_actual_type() -> None:
    result = evaluate(
        _records("list_value", None, [None, None], source_type=("OFTIntegerList", "OFSTNone")),
        _field_type_contract(field="list_value", expected_type="integer"),
    )

    assert result.verdict is Verdict.FAIL
    assert len(result.findings) == 1
    assert result.findings[0].details["actual_type"] is None
    assert result.findings[0].details["actual_source_type"] == SourceType(
        "OFTIntegerList", "OFSTNone"
    )


def test_a_source_type_without_a_subtype_is_named_alone_in_the_message() -> None:
    result = evaluate(
        _records("real_value", _LogicalType.REAL, [1.5], source_type=("double", None)),
        _field_type_contract(field="real_value", expected_type="integer"),
    )

    assert result.findings[0].message == (
        "Field 'real_value' in layer 'records' has source type "
        "'double', not expected logical type 'integer'."
    )
