from __future__ import annotations

from collections.abc import Mapping

import pytest

from conformance_surfaces import validate_through_core_and_cli
from geolint_core import (
    ContractValidationError,
    ExecutionControl,
    ResourceBudget,
    TechnicalFailure,
    validate_delivery_package,
)


def _budget() -> ResourceBudget:
    return ResourceBudget.phase01_local_v1()


def _control() -> ExecutionControl:
    return ExecutionControl(max_elapsed_seconds=1.0)


def _contract_bytes(**replacements: str) -> bytes:
    contract = {
        "schema_version": "1",
        "contract_id": "phase01-reference",
        "contract_version": "1.0.0",
        "expected_crs": "EPSG:2180",
        "rules": """
  - rule_id: required_layers
    type: required_layers
    severity: error
    suggested_action: Add the missing layer.
    config:
      layers:
        - lines
""".rstrip(),
    }
    contract.update(replacements)
    return (
        f"schema_version: {contract['schema_version']}\n"
        f"contract_id: {contract['contract_id']}\n"
        f"contract_version: {contract['contract_version']}\n"
        f"expected_crs: {contract['expected_crs']}\n"
        f"rules:\n{contract['rules']}\n"
    ).encode()


def _assert_contract_error(
    contract_bytes: bytes,
    *,
    expected_codes: set[str],
) -> ContractValidationError:
    with pytest.raises(ContractValidationError) as error:
        validate_through_core_and_cli(
            b"not a supported package yet",
            contract_bytes,
            resource_budget=_budget(),
            execution_control=_control(),
        )

    diagnostics = error.value.details["diagnostics"]
    assert isinstance(diagnostics, tuple)
    assert expected_codes <= {diagnostic["code"] for diagnostic in diagnostics}
    assert error.value.code == "contract_validation_failed"
    return error.value


def test_valid_schema_v1_contract_loads_before_delivery_package_ingestion() -> None:
    with pytest.raises(TechnicalFailure) as error:
        validate_delivery_package(
            b"not a supported package yet",
            _contract_bytes(),
            resource_budget=_budget(),
            execution_control=_control(),
        )

    assert error.value.code == "unsupported_package_format"


def test_contract_failure_takes_precedence_over_invalid_delivery_content() -> None:
    error = _assert_contract_error(
        b"schema_version: 2\n",
        expected_codes={
            "missing_required_field",
            "unsupported_schema_version",
        },
    )

    assert error.details["schema_version"] == 1


@pytest.mark.parametrize(
    ("contract_bytes", "expected_codes"),
    [
        (
            _contract_bytes(contract_id="Phase01"),
            {"invalid_contract_id"},
        ),
        (
            _contract_bytes(contract_version="1"),
            {"invalid_contract_version"},
        ),
        (
            _contract_bytes(expected_crs="epsg:2180"),
            {"invalid_expected_crs"},
        ),
        (
            _contract_bytes(rules="  []"),
            {"missing_rules"},
        ),
        (
            _contract_bytes(
                rules="""
  - rule_id: RequiredLayers
    type: required_layers
    severity: error
    suggested_action: Add the missing layer.
    config:
      layers:
        - lines
""".rstrip()
            ),
            {"invalid_rule_id"},
        ),
        (
            _contract_bytes(
                rules="""
  - rule_id: required_layers
    type: custom_rule
    severity: error
    suggested_action: Add the missing layer.
    config:
      layers:
        - lines
""".rstrip()
            ),
            {"unknown_rule_type"},
        ),
        (
            _contract_bytes(
                rules="""
  - rule_id: required_layers
    type: required_layers
    severity: blocker
    suggested_action: Add the missing layer.
    config:
      layers:
        - lines
""".rstrip()
            ),
            {"invalid_rule_severity"},
        ),
        (
            _contract_bytes(
                rules="""
  - rule_id: required_layers
    type: required_layers
    severity: error
    suggested_action: ""
    config:
      layers:
        - lines
""".rstrip()
            ),
            {"invalid_suggested_action"},
        ),
    ],
)
def test_contract_schema_diagnostics_are_deterministic(
    contract_bytes: bytes,
    expected_codes: set[str],
) -> None:
    first = _assert_contract_error(contract_bytes, expected_codes=expected_codes)
    second = _assert_contract_error(contract_bytes, expected_codes=expected_codes)

    assert first.details == second.details


def test_unknown_and_duplicate_fields_are_rejected() -> None:
    _assert_contract_error(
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
    ],
)
def test_forbidden_yaml_features_are_rejected(
    contract_bytes: bytes,
    expected_code: str,
) -> None:
    _assert_contract_error(contract_bytes, expected_codes={expected_code})


def test_optional_bbox_boundary_is_validated() -> None:
    valid_boundary = b"""
schema_version: 1
contract_id: phase01-reference
contract_version: 1.0.0
expected_crs: EPSG:2180
boundary:
  bbox: [0, 1, 2, 3]
rules:
  - rule_id: required_layers
    type: required_layers
    severity: error
    suggested_action: Add the missing layer.
    config:
      layers:
        - lines
"""

    with pytest.raises(TechnicalFailure):
        validate_delivery_package(
            b"not a supported package yet",
            valid_boundary,
            resource_budget=_budget(),
            execution_control=_control(),
        )

    _assert_contract_error(
        valid_boundary.replace(b"bbox: [0, 1, 2, 3]", b"bbox: [0, 1, 2]"),
        expected_codes={"invalid_boundary"},
    )


def test_document_safeguards_accept_boundary_and_reject_excess() -> None:
    exactly_256_rules = "\n".join(
        f"""  - rule_id: required_layers_{index}
    type: required_layers
    severity: error
    suggested_action: Add the missing layer.
    config:
      layers:
        - layer_{index}"""
        for index in range(256)
    )
    with pytest.raises(TechnicalFailure):
        validate_delivery_package(
            b"not a supported package yet",
            _contract_bytes(rules=exactly_256_rules),
            resource_budget=_budget(),
            execution_control=_control(),
        )

    too_many_rules = (
        exactly_256_rules
        + """
  - rule_id: required_layers_extra
    type: required_layers
    severity: error
    suggested_action: Add the missing layer.
    config:
      layers:
        - extra
"""
    )
    _assert_contract_error(
        _contract_bytes(rules=too_many_rules),
        expected_codes={"too_many_rules"},
    )


@pytest.mark.parametrize(
    ("contract_bytes", "expected_codes"),
    [
        (b"a" * (1_048_576 + 1), {"source_too_large"}),
        ((b"a" * 257) + b": value\n", {"mapping_key_too_large"}),
        (
            _contract_bytes(contract_id=("a" * 129)),
            {"identifier_too_large"},
        ),
        (
            _contract_bytes(
                rules="""
  - rule_id: required_layers
    type: required_layers
    severity: error
    suggested_action: """
                + ("A" * 4097)
                + """
    config:
      layers:
        - lines
""".rstrip()
            ),
            {"text_too_large"},
        ),
    ],
)
def test_fixed_document_safeguards_reject_excess(
    contract_bytes: bytes,
    expected_codes: set[str],
) -> None:
    _assert_contract_error(contract_bytes, expected_codes=expected_codes)


def _assert_contract_loads(contract_bytes: bytes) -> None:
    with pytest.raises(TechnicalFailure) as error:
        validate_through_core_and_cli(
            b"not a supported package yet",
            contract_bytes,
            resource_budget=_budget(),
            # Accepted size boundaries need ample wall time on slower hosts.
            execution_control=ExecutionControl(max_elapsed_seconds=10.0),
        )
    assert error.value.code == "unsupported_package_format"


def test_fixed_document_safeguards_accept_exact_boundaries() -> None:
    base_contract = _contract_bytes()
    exact_source_padding = 1_048_576 - len(base_contract) - len(b"\n# ")
    _assert_contract_loads(base_contract + b"\n# " + (b"a" * exact_source_padding))

    exact_key = "a" * 256
    exact_key_error = _assert_contract_error(
        _contract_bytes(
            rules=f"""
  - rule_id: required_layers
    type: required_columns
    severity: error
    suggested_action: Add the missing layer.
    config:
      {exact_key}: value
""".rstrip()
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
    exact_scalar_error = _assert_contract_error(
        _contract_bytes(
            rules=f"""
  - rule_id: required_layers
    type: required_columns
    severity: error
    suggested_action: Add the missing layer.
    config:
      value: {exact_scalar}
""".rstrip()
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

    exact_text = "A" * 4_096
    _assert_contract_loads(
        _contract_bytes(
            rules=f"""
  - rule_id: required_layers
    type: required_layers
    severity: error
    suggested_action: {exact_text}
    config:
      layers:
        - lines
""".rstrip()
        )
    )

    exact_identifier = "r" + ("a" * 127)
    _assert_contract_loads(
        _contract_bytes(
            rules=f"""
  - rule_id: {exact_identifier}
    type: required_layers
    severity: error
    suggested_action: Add the missing layer.
    config:
      layers:
        - lines
""".rstrip()
        )
    )

    exact_wkt_points = (
        [f"{index} 0" for index in range(4_999)]
        + [f"{index} 1" for index in range(4_998, -1, -1)]
        + ["0 0.5", "0 0"]
    )
    exact_wkt = "POLYGON ((" + ", ".join(exact_wkt_points) + "))"
    _assert_contract_loads(
        b"""
schema_version: 1
contract_id: phase01-reference
contract_version: 1.0.0
expected_crs: EPSG:2180
boundary:
  wkt: """
        + exact_wkt.encode()
        + b"""
rules:
  - rule_id: required_layers
    type: required_layers
    severity: error
    suggested_action: Add the missing layer.
    config:
      layers:
        - lines
"""
    )


@pytest.mark.parametrize(
    ("contract_bytes", "expected_codes"),
    [
        (
            _contract_bytes(
                rules="""
  - rule_id: required_layers
    type: required_layers
    severity: error
    suggested_action: Add the missing layer.
    config:
      value: """
                + ("a" * 524_289)
                + """
""".rstrip()
            ),
            {"scalar_too_large"},
        ),
        (
            b"""
schema_version: 1
contract_id: phase01-reference
contract_version: 1.0.0
expected_crs: EPSG:2180
boundary:
  wkt: """
            + (
                "POLYGON (("
                + ", ".join([f"{index} {index}" for index in range(10_000)] + ["0 0"])
                + "))"
            ).encode()
            + b"""
rules:
  - rule_id: required_layers
    type: required_layers
    severity: error
    suggested_action: Add the missing layer.
    config:
      layers:
        - lines
""",
            {"boundary_too_large"},
        ),
        (
            _contract_bytes(contract_version="0"),
            {"invalid_contract_version"},
        ),
        (
            b"""
schema_version: 1
contract_id: phase01-reference
contract_version: 1.0.0
expected_crs: EPSG:2180
boundary:
  wkt: POLYGON not-wkt
rules:
  - rule_id: required_layers
    type: required_layers
    severity: error
    suggested_action: Add the missing layer.
    config:
      layers:
        - lines
""",
            {"invalid_boundary"},
        ),
    ],
)
def test_more_fixed_document_safeguards_reject_excess(
    contract_bytes: bytes,
    expected_codes: set[str],
) -> None:
    _assert_contract_error(contract_bytes, expected_codes=expected_codes)


def _nested_yaml_mapping(level_count: int) -> str:
    nested = "value"
    for index in range(level_count, 0, -1):
        nested = f"level_{index}:\n" + "  " + nested.replace("\n", "\n  ")
    return "\n".join(f"      {line}" for line in nested.splitlines())


def test_container_depth_safeguard_accepts_exact_boundary_and_rejects_excess() -> None:
    exact_depth_error = _assert_contract_error(
        _contract_bytes(
            rules=f"""
  - rule_id: required_layers
    type: required_columns
    severity: error
    suggested_action: Add the missing layer.
    config:
{_nested_yaml_mapping(25)}
""".rstrip()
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

    _assert_contract_error(
        _contract_bytes(
            rules=f"""
  - rule_id: required_layers
    type: required_layers
    severity: error
    suggested_action: Add the missing layer.
    config:
{_nested_yaml_mapping(30)}
""".rstrip()
        ),
        expected_codes={"container_depth_exceeded"},
    )


def test_node_count_safeguard_rejects_excess() -> None:
    _assert_contract_error(
        _contract_bytes(
            rules="""
  - rule_id: required_layers
    type: required_layers
    severity: error
    suggested_action: Add the missing layer.
    config:
      values:
"""
            + "\n".join(f"        - item_{index}" for index in range(20_000))
        ),
        expected_codes={"too_many_nodes"},
    )


def test_contract_error_details_are_read_only() -> None:
    error = _assert_contract_error(
        _contract_bytes(contract_id="Phase01"),
        expected_codes={"invalid_contract_id"},
    )

    with pytest.raises(TypeError):
        error.details["diagnostics"] = ()  # type: ignore[index]
    diagnostics = error.details["diagnostics"]
    assert isinstance(diagnostics, tuple)
    assert isinstance(diagnostics[0], Mapping)
