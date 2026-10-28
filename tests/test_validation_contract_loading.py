from __future__ import annotations

from collections.abc import Mapping

import pytest

from geolint_core import ContractValidationError, TechnicalFailure, load_validation_contract
from support.contracts import contract, rule
from support.validation import validate

_UNSUPPORTED_PACKAGE = b"not a supported package yet"
_ACTION = "Add the missing layer."
_REQUIRED_LINES = rule(
    "required_layers", "required_layers", "{layers: [lines]}", suggested_action=_ACTION
)


def _contract_error(source: bytes, *, expected_codes: set[str]) -> ContractValidationError:
    with pytest.raises(ContractValidationError) as error:
        load_validation_contract(source)

    diagnostics = error.value.details["diagnostics"]
    assert isinstance(diagnostics, tuple)
    assert expected_codes <= {diagnostic["code"] for diagnostic in diagnostics}
    assert error.value.code == "contract_validation_failed"
    return error.value


def test_valid_schema_v1_contract_loads_before_dataset_artifact_ingestion() -> None:
    with pytest.raises(TechnicalFailure) as error:
        validate(_UNSUPPORTED_PACKAGE, contract(_REQUIRED_LINES))

    assert error.value.code == "unsupported_dataset_artifact_format"


def test_contract_failure_takes_precedence_over_invalid_dataset_artifact_content() -> None:
    with pytest.raises(ContractValidationError) as error:
        validate(_UNSUPPORTED_PACKAGE, b"schema_version: 2\n")

    diagnostics = error.value.details["diagnostics"]
    assert isinstance(diagnostics, tuple)
    assert {"missing_required_field", "unsupported_schema_version"} <= {
        diagnostic["code"] for diagnostic in diagnostics
    }
    assert error.value.code == "contract_validation_failed"
    assert error.value.details["schema_version"] == 1


@pytest.mark.parametrize(
    ("contract_bytes", "expected_codes"),
    [
        (contract(_REQUIRED_LINES, contract_id="Phase01"), {"invalid_contract_id"}),
        (contract(_REQUIRED_LINES, contract_version="1"), {"invalid_contract_version"}),
        (contract(_REQUIRED_LINES, expected_crs="epsg:2180"), {"invalid_expected_crs"}),
        (contract(), {"missing_rules"}),
        (
            contract(
                rule(
                    "RequiredLayers",
                    "required_layers",
                    "{layers: [lines]}",
                    suggested_action=_ACTION,
                )
            ),
            {"invalid_rule_id"},
        ),
        (
            contract(
                rule(
                    "required_layers", "custom_rule", "{layers: [lines]}", suggested_action=_ACTION
                )
            ),
            {"unknown_rule_type"},
        ),
        (
            contract(
                rule(
                    "required_layers",
                    "required_layers",
                    "{layers: [lines]}",
                    severity="blocker",
                    suggested_action=_ACTION,
                )
            ),
            {"invalid_rule_severity"},
        ),
        (
            contract(
                rule(
                    "required_layers", "required_layers", "{layers: [lines]}", suggested_action='""'
                )
            ),
            {"invalid_suggested_action"},
        ),
    ],
)
def test_contract_schema_diagnostics_are_deterministic(
    contract_bytes: bytes,
    expected_codes: set[str],
) -> None:
    first = _contract_error(contract_bytes, expected_codes=expected_codes)
    second = _contract_error(contract_bytes, expected_codes=expected_codes)

    assert first.details == second.details


def test_unknown_and_duplicate_fields_are_rejected() -> None:
    _contract_error(
        b"""
schema_version: 1
contract_id: phase01-reference
contract_id: duplicate
contract_version: 1.0.0
expected_crs: EPSG:2180
unexpected: value
rules:
  - rule_id: required_layers
    type: required_layers
    severity: error
    suggested_action: Add the missing layer.
    config:
      layers:
        - lines
""",
        expected_codes={"duplicate_key", "unknown_field"},
    )


@pytest.mark.parametrize(
    ("contract_bytes", "expected_code"),
    [
        (b"schema_version: !custom 1\n", "forbidden_yaml_tag"),
        (b"schema_version: &schema 1\ncopy: *schema\n", "forbidden_yaml_alias"),
        (b"---\nschema_version: 1\n---\nschema_version: 1\n", "multiple_documents"),
        (b"schema_version: 2026-09-24\n", "forbidden_yaml_tag"),
        # A plain `<<` resolves to the merge tag rather than text, so it is rejected as a
        # non-string key; only a quoted `<<` reaches the merge-key diagnostic. Both codes
        # predate the YAML gate, which had to keep them.
        (b"<<: {schema_version: 1}\n", "invalid_mapping_key"),
        (b"'<<': {schema_version: 1}\n", "forbidden_yaml_alias"),
        (b"schema_version: &schema 1\nrules: &schema []\n", "malformed_yaml"),
    ],
)
def test_forbidden_yaml_features_are_rejected(
    contract_bytes: bytes,
    expected_code: str,
) -> None:
    _contract_error(contract_bytes, expected_codes={expected_code})


def test_optional_bbox_boundary_is_validated() -> None:
    with pytest.raises(TechnicalFailure):
        validate(_UNSUPPORTED_PACKAGE, contract(_REQUIRED_LINES, boundary="{bbox: [0, 1, 2, 3]}"))

    _contract_error(
        contract(_REQUIRED_LINES, boundary="{bbox: [0, 1, 2]}"),
        expected_codes={"invalid_boundary"},
    )


def test_document_safeguards_accept_boundary_and_reject_excess() -> None:
    exactly_256_rules = [
        rule(
            f"required_layers_{index}",
            "required_layers",
            f"{{layers: [layer_{index}]}}",
            suggested_action=_ACTION,
        )
        for index in range(256)
    ]
    with pytest.raises(TechnicalFailure):
        validate(_UNSUPPORTED_PACKAGE, contract(*exactly_256_rules))

    too_many_rules = [
        *exactly_256_rules,
        rule(
            "required_layers_extra",
            "required_layers",
            "{layers: [extra]}",
            suggested_action=_ACTION,
        ),
    ]
    _contract_error(contract(*too_many_rules), expected_codes={"too_many_rules"})


@pytest.mark.parametrize(
    ("contract_bytes", "expected_codes"),
    [
        (b"a" * (1_048_576 + 1), {"source_too_large"}),
        ((b"a" * 257) + b": value\n", {"mapping_key_too_large"}),
        (contract(_REQUIRED_LINES, contract_id="a" * 129), {"identifier_too_large"}),
        (
            contract(
                rule(
                    "required_layers",
                    "required_layers",
                    "{layers: [lines]}",
                    suggested_action="A" * 4097,
                )
            ),
            {"text_too_large"},
        ),
    ],
)
def test_fixed_document_safeguards_reject_excess(
    contract_bytes: bytes,
    expected_codes: set[str],
) -> None:
    _contract_error(contract_bytes, expected_codes=expected_codes)


def test_fixed_document_safeguards_accept_exact_boundaries() -> None:
    base_contract = contract(_REQUIRED_LINES)
    exact_source_padding = 1_048_576 - len(base_contract) - len(b"\n# ")
    load_validation_contract(base_contract + b"\n# " + (b"a" * exact_source_padding))

    exact_key = "a" * 256
    exact_key_error = _contract_error(
        contract(
            rule(
                "required_layers",
                "required_columns",
                f"{{{exact_key}: value}}",
                suggested_action=_ACTION,
            )
        ),
        expected_codes={"unknown_field"},
    )
    exact_key_diagnostics = exact_key_error.details["diagnostics"]
    assert isinstance(exact_key_diagnostics, tuple)
    assert "mapping_key_too_large" not in {
        diagnostic["code"]
        for diagnostic in exact_key_diagnostics
        if isinstance(diagnostic, Mapping)
    }

    exact_scalar = "a" * 524_288
    exact_scalar_error = _contract_error(
        contract(
            rule(
                "required_layers",
                "required_columns",
                f"{{value: {exact_scalar}}}",
                suggested_action=_ACTION,
            )
        ),
        expected_codes={"unknown_field"},
    )
    exact_scalar_diagnostics = exact_scalar_error.details["diagnostics"]
    assert isinstance(exact_scalar_diagnostics, tuple)
    assert "scalar_too_large" not in {
        diagnostic["code"]
        for diagnostic in exact_scalar_diagnostics
        if isinstance(diagnostic, Mapping)
    }

    load_validation_contract(
        contract(
            rule(
                "required_layers",
                "required_layers",
                "{layers: [lines]}",
                suggested_action="A" * 4_096,
            )
        )
    )

    exact_identifier = "r" + ("a" * 127)
    load_validation_contract(
        contract(
            rule(exact_identifier, "required_layers", "{layers: [lines]}", suggested_action=_ACTION)
        )
    )

    exact_wkt_points = (
        [f"{index} 0" for index in range(4_999)]
        + [f"{index} 1" for index in range(4_998, -1, -1)]
        + ["0 0.5", "0 0"]
    )
    exact_wkt = "POLYGON ((" + ", ".join(exact_wkt_points) + "))"
    load_validation_contract(contract(_REQUIRED_LINES, boundary=f"\n  wkt: {exact_wkt}"))


@pytest.mark.parametrize(
    ("contract_bytes", "expected_codes"),
    [
        (
            contract(
                rule(
                    "required_layers",
                    "required_layers",
                    "{value: " + ("a" * 524_289) + "}",
                    suggested_action=_ACTION,
                )
            ),
            {"scalar_too_large"},
        ),
        (
            contract(
                _REQUIRED_LINES,
                boundary=(
                    "\n  wkt: POLYGON (("
                    + ", ".join([f"{index} {index}" for index in range(10_000)] + ["0 0"])
                    + "))"
                ),
            ),
            {"boundary_too_large"},
        ),
        (contract(_REQUIRED_LINES, contract_version="0"), {"invalid_contract_version"}),
        (
            contract(_REQUIRED_LINES, boundary="\n  wkt: POLYGON not-wkt"),
            {"invalid_boundary"},
        ),
    ],
)
def test_more_fixed_document_safeguards_reject_excess(
    contract_bytes: bytes,
    expected_codes: set[str],
) -> None:
    _contract_error(contract_bytes, expected_codes=expected_codes)


def _nested_yaml_mapping(level_count: int) -> str:
    nested = "value"
    for index in range(level_count, 0, -1):
        nested = f"level_{index}:\n" + "  " + nested.replace("\n", "\n  ")
    return "\n".join(f"      {line}" for line in nested.splitlines())


def test_container_depth_safeguard_accepts_exact_boundary_and_rejects_excess() -> None:
    exact_depth_error = _contract_error(
        contract(
            rule(
                "required_layers",
                "required_columns",
                "\n" + _nested_yaml_mapping(25),
                suggested_action=_ACTION,
            )
        ),
        expected_codes={"unknown_field"},
    )
    exact_depth_diagnostics = exact_depth_error.details["diagnostics"]
    assert isinstance(exact_depth_diagnostics, tuple)
    assert "container_depth_exceeded" not in {
        diagnostic["code"]
        for diagnostic in exact_depth_diagnostics
        if isinstance(diagnostic, Mapping)
    }

    _contract_error(
        contract(
            rule(
                "required_layers",
                "required_layers",
                "\n" + _nested_yaml_mapping(30),
                suggested_action=_ACTION,
            )
        ),
        expected_codes={"container_depth_exceeded"},
    )


def test_node_count_safeguard_rejects_excess() -> None:
    _contract_error(
        contract(
            rule(
                "required_layers",
                "required_layers",
                "\n      values:\n"
                + "\n".join(f"        - item_{index}" for index in range(20_000)),
                suggested_action=_ACTION,
            )
        ),
        expected_codes={"too_many_nodes"},
    )


def test_contract_error_details_are_read_only() -> None:
    error = _contract_error(
        contract(_REQUIRED_LINES, contract_id="Phase01"),
        expected_codes={"invalid_contract_id"},
    )

    with pytest.raises(TypeError):
        error.details["diagnostics"] = ()  # type: ignore[index]
    diagnostics = error.details["diagnostics"]
    assert isinstance(diagnostics, tuple)
    assert isinstance(diagnostics[0], Mapping)
