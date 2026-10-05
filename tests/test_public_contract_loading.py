from __future__ import annotations

from collections.abc import MutableMapping
from dataclasses import FrozenInstanceError
from typing import Any, NoReturn, cast

import pytest

from geolint_core import (
    ContractValidationError,
    InvalidValidationRequestError,
    TechnicalFailure,
    ValidationContract,
    load_validation_contract,
)
from support.contracts import contract, rule

_CONTRACT = contract(
    rule(
        "line_id_text",
        "field_types",
        "{layer: lines, field: line_id, expected_type: string}",
        suggested_action="Store line_id as text.",
    ),
    rule(
        "line_id_required",
        "required_columns",
        "{layer: lines, columns: [line_id]}",
        suggested_action="Add line_id.",
    ),
    rule("lines_required", "required_layers", "{layers: [lines]}", suggested_action="Add lines."),
)


def test_valid_contract_exposes_its_rule_identifiers_and_rule_types_in_declaration_order() -> None:
    loaded = load_validation_contract(_CONTRACT)

    assert isinstance(loaded, ValidationContract)
    assert list(loaded.rule_types.items()) == [
        ("line_id_text", "field_types"),
        ("line_id_required", "required_columns"),
        ("lines_required", "required_layers"),
    ]


def test_valid_contract_exposes_its_content_identity_and_contract_details() -> None:
    source = (
        b"schema_version: 1\n"
        b"contract_id: roads-acceptance\n"
        b"contract_version: 2.3.1\n"
        b"expected_crs: EPSG:2180\n"
        b"rules:\n"
        b"  - rule_id: lines_required\n"
        b"    type: required_layers\n"
        b"    severity: error\n"
        b"    suggested_action: Add lines.\n"
        b"    config: {layers: [lines]}\n"
    )

    loaded = load_validation_contract(source)

    # Computed with `sha256sum` over the source above.
    assert loaded.content_sha256 == (
        "sha256:832b5c3ee59430c19da6fb0774806b2128f8c65eb5339412f5bad748a53c0b7c"
    )
    assert (
        loaded.contract_id,
        loaded.contract_version,
        loaded.schema_version,
        loaded.expected_crs,
    ) == ("roads-acceptance", "2.3.1", 1, "EPSG:2180")


def test_content_identity_distinguishes_bytes_that_declare_the_same_contract() -> None:
    reformatted = _CONTRACT.replace(b"rules:\n", b"rules:  # declared Rules\n")

    assert (
        load_validation_contract(reformatted).rule_types
        == load_validation_contract(_CONTRACT).rule_types
    )
    assert (
        load_validation_contract(reformatted).content_sha256
        != load_validation_contract(_CONTRACT).content_sha256
    )


def test_validation_contract_is_immutable_through_its_public_interface() -> None:
    loaded = load_validation_contract(_CONTRACT)

    with pytest.raises(FrozenInstanceError):
        cast(Any, loaded).rule_types = {}
    with pytest.raises(TypeError):
        cast(MutableMapping[str, str], loaded.rule_types)["lines_required"] = "unique_values"
    assert loaded.rule_types["lines_required"] == "required_layers"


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
    exception_type: type[Exception], code: str
) -> None:
    library_error = exception_type("secret at /private/library-path")

    class FaultyBytes(bytes):
        """Contract bytes that fail inside the engine as soon as loading reads them."""

        def decode(self, encoding: str = "utf-8", errors: str = "strict") -> NoReturn:
            raise library_error

    with pytest.raises(TechnicalFailure) as error:
        load_validation_contract(FaultyBytes(_CONTRACT))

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
