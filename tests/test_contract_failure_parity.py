"""The core and the CLI report the same Contract Validation Failure in every reporting phase.

Contract diagnostic cases run through public contract loading only; this smaller set
keeps validation and the CLI honest against it, one case per reporting phase.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from geolint_cli.main import click_cli
from geolint_core import ContractValidationError, load_validation_contract
from support.contracts import contract, rule
from support.validation import validate

_UNSUPPORTED_PACKAGE = b"not a supported package yet"


@pytest.mark.parametrize(
    ("source", "expected_codes"),
    [
        pytest.param(
            b"schema_version: &schema 1\ncopy: *schema\n",
            ["forbidden_yaml_alias"] * 3,
            id="structural",
        ),
        pytest.param(
            contract(
                rule("lines_in_range", "coordinate_range", "{layer: lines}"),
                rule("required", "custom_rule", "{layers: [lines]}"),
                contract_id="Phase01",
            ),
            ["invalid_contract_id", "missing_boundary", "unknown_rule_type"],
            id="contract-and-rule-declaration",
        ),
        pytest.param(
            contract(rule("line_id_required", "required_columns", "{layer: lines, columns: [x]}")),
            ["missing_prerequisite_provider"],
            id="plan",
        ),
    ],
)
def test_core_and_cli_report_the_same_contract_validation_failure(
    tmp_path: Path, source: bytes, expected_codes: list[str]
) -> None:
    with pytest.raises(ContractValidationError) as loaded:
        load_validation_contract(source)
    with pytest.raises(ContractValidationError) as validated:
        validate(_UNSUPPORTED_PACKAGE, source)
    contract_path = tmp_path / "contract.yml"
    contract_path.write_bytes(source)
    cli = CliRunner().invoke(
        click_cli,
        ["validate", "-", "--contract", str(contract_path), "--error-format", "json"],
        input=_UNSUPPORTED_PACKAGE,
    )

    failure = loaded.value
    diagnostics = failure.details["diagnostics"]
    assert isinstance(diagnostics, tuple)
    assert sorted(diagnostic["code"] for diagnostic in diagnostics) == expected_codes
    assert (validated.value.code, validated.value.message, validated.value.details) == (
        failure.code,
        failure.message,
        failure.details,
    )
    assert cli.exit_code == 3
    assert cli.stdout_bytes == b""
    reported = json.loads(cli.stderr_bytes)
    assert (reported["kind"], reported["code"]) == ("contract_validation_failure", failure.code)
    assert reported["details"] == json.loads(json.dumps(failure.details, default=dict))
