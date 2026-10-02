from __future__ import annotations

from collections.abc import MutableMapping
from dataclasses import FrozenInstanceError
from typing import Any, NoReturn, cast

import pytest
import yaml

from geolint_core import (
    ContractValidationError,
    InvalidValidationRequestError,
    TechnicalFailure,
    ValidationContract,
    load_validation_contract,
)

_CONTRACT = b"""\
schema_version: 1
contract_id: phase01-reference
contract_version: 1.0.0
expected_crs: EPSG:2180
rules:
  - rule_id: line_id_text
    type: field_types
    severity: error
    suggested_action: Store line_id as text.
    config: {layer: lines, field: line_id, expected_type: string}
  - rule_id: line_id_required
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


def test_valid_contract_exposes_its_rule_identifiers_and_rule_types_in_declaration_order() -> None:
    contract = load_validation_contract(_CONTRACT)

    assert isinstance(contract, ValidationContract)
    assert list(contract.rule_types.items()) == [
        ("line_id_text", "field_types"),
        ("line_id_required", "required_columns"),
        ("lines_required", "required_layers"),
    ]


def test_validation_contract_is_immutable_through_its_public_interface() -> None:
    contract = load_validation_contract(_CONTRACT)

    with pytest.raises(FrozenInstanceError):
        cast(Any, contract).rule_types = {}
    with pytest.raises(TypeError):
        cast(MutableMapping[str, str], contract.rule_types)["lines_required"] = "unique_values"
    assert contract.rule_types["lines_required"] == "required_layers"


@pytest.mark.parametrize("contract_bytes", [b"", bytearray(_CONTRACT), _CONTRACT.decode()])
def test_invalid_validation_contract_bytes_are_rejected_as_invalid_request(
    contract_bytes: object,
) -> None:
    with pytest.raises(InvalidValidationRequestError) as error:
        load_validation_contract(cast(bytes, contract_bytes))

    assert error.value.code == "invalid_validation_contract_bytes"
    assert error.value.details == {"field": "validation_contract_bytes"}


def test_planning_diagnostics_are_contract_validation_failures() -> None:
    with pytest.raises(ContractValidationError) as error:
        load_validation_contract(
            _CONTRACT.replace(b"config: {layers: [lines]}", b"config: {layers: [points]}")
        )

    assert error.value.code == "contract_validation_failed"
    assert error.value.details["diagnostics"] == (
        {
            "code": "missing_prerequisite_provider",
            "path": "$.rules[0]",
            "message": "No Rule provides the layer_present prerequisite for 'lines'.",
        },
        {
            "code": "missing_prerequisite_provider",
            "path": "$.rules[1]",
            "message": "No Rule provides the layer_present prerequisite for 'lines'.",
        },
    )


@pytest.mark.parametrize(
    ("exception_type", "code"),
    [(MemoryError, "engine_resource_exhausted"), (ValueError, "engine_internal_error")],
)
def test_engine_fault_while_loading_is_a_technical_failure(
    monkeypatch: pytest.MonkeyPatch, exception_type: type[Exception], code: str
) -> None:
    library_error = exception_type("secret at /private/library-path")

    def failed_load(*args: object, **kwargs: object) -> NoReturn:
        raise library_error

    monkeypatch.setattr(yaml, "safe_load", failed_load)
    with pytest.raises(TechnicalFailure) as error:
        load_validation_contract(_CONTRACT)

    assert error.value.code == code
    assert error.value.__cause__ is library_error
    assert error.value.diagnostic is not None
    assert error.value.diagnostic.details == {}
    assert "secret" not in error.value.message


def _diagnostic(code: str, path: str, message: str) -> dict[str, str]:
    return {"code": code, "path": path, "message": message}


_UNCLOSED_FLOW = (
    "Validation Contract YAML is malformed: expected ',' or ']', but got '<stream end>'."
)


@pytest.mark.parametrize(
    ("contract_bytes", "diagnostics"),
    [
        pytest.param(
            b"\xff" + _CONTRACT,
            [_diagnostic("invalid_utf8", "$", "Validation Contract source must be UTF-8.")],
            id="invalid-utf8",
        ),
        pytest.param(
            # The event scan and the composition both report the same parser error.
            b"rules: [unclosed\n",
            [_diagnostic("malformed_yaml", "$", _UNCLOSED_FLOW)] * 2,
            id="malformed-yaml-while-scanning",
        ),
        pytest.param(
            _CONTRACT + b"  - *undefined\n",
            [
                _diagnostic(
                    "forbidden_yaml_alias", "$", "Validation Contract YAML must not use aliases."
                ),
                # An alias event carries its alias name as an anchor.
                _diagnostic(
                    "forbidden_yaml_alias", "$", "Validation Contract YAML must not use anchors."
                ),
                _diagnostic(
                    "malformed_yaml",
                    "$",
                    "Validation Contract YAML is malformed: found undefined alias 'undefined'.",
                ),
            ],
            id="malformed-yaml-while-composing",
        ),
        pytest.param(
            _CONTRACT.replace(b"contract_id:", b"1: one\ncontract_id:"),
            [
                _diagnostic(
                    "invalid_mapping_key",
                    "$.<key>",
                    "Validation Contract mapping keys must be strings.",
                )
            ],
            id="invalid-mapping-key",
        ),
        pytest.param(
            _CONTRACT + b"  - not a mapping\n",
            [_diagnostic("invalid_rule", "$.rules[3]", "Each Rule declaration must be a mapping.")],
            id="invalid-rule",
        ),
        pytest.param(
            _CONTRACT.replace(b"rule_id: line_id_required", b"rule_id: line_id_text"),
            [
                _diagnostic(
                    "duplicate_rule_id", "$.rules[1].rule_id", "Rule identifiers must be unique."
                )
            ],
            id="duplicate-rule-id",
        ),
    ],
)
def test_contract_diagnostics_are_reported_with_their_code_path_and_message(
    contract_bytes: bytes, diagnostics: list[dict[str, str]]
) -> None:
    with pytest.raises(ContractValidationError) as error:
        load_validation_contract(contract_bytes)

    assert error.value.code == "contract_validation_failed"
    assert error.value.details["diagnostics"] == tuple(diagnostics)
