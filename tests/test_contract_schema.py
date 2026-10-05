from __future__ import annotations

import ast
from collections.abc import Mapping
from pathlib import Path

import pytest

import geolint_core._validation_contract
from geolint_core import ContractValidationError, load_validation_contract
from geolint_core._rule_types import REGISTRY
from geolint_core._validation_contract._schema import CONTRACT_SCHEMA, RULE_SCHEMA
from support.contracts import contract, rule


def test_root_and_rule_header_fields_are_declared_by_the_contract_schema() -> None:
    assert [name for name, _ in CONTRACT_SCHEMA.fields] == [
        "schema_version",
        "contract_id",
        "contract_version",
        "expected_crs",
        "boundary",
        "rules",
    ]
    assert [name for name, _ in RULE_SCHEMA.fields] == [
        "rule_id",
        "type",
        "severity",
        "suggested_action",
        "config",
    ]


def test_no_contract_loading_code_names_a_rule_type() -> None:
    package = Path(geolint_core._validation_contract.__file__).parent
    named = sorted(
        f"{path.name}: {name}"
        for path in package.rglob("*.py")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        for name in _names(node) & set(REGISTRY)
    )

    assert named == []


def _names(node: ast.AST) -> set[str]:
    match node:
        case ast.Constant(value=str(value)):
            return {value}
        case ast.Name(id=name) | ast.Attribute(attr=name) | ast.alias(name=name):
            return set(name.split("."))
        case ast.ImportFrom(module=str(module)):
            return set(module.split("."))
    return set()


def _diagnostics(contract_bytes: bytes) -> list[tuple[str, str]]:
    with pytest.raises(ContractValidationError) as error:
        load_validation_contract(contract_bytes)
    diagnostics = error.value.details["diagnostics"]
    assert isinstance(diagnostics, tuple)
    return [
        (str(diagnostic["code"]), str(diagnostic["path"]))
        for diagnostic in diagnostics
        if isinstance(diagnostic, Mapping)
    ]


def test_a_rule_with_an_invalid_declaration_still_triggers_its_needs() -> None:
    diagnostics = _diagnostics(
        contract(
            rule("lines_within", "within_boundary", "[]", severity="fatal"),
            rule("endpoints", "endpoint_near_feature", "{line_layer: lines, max_distance_m: 0}"),
            expected_crs="EPSG:4326",
        )
    )

    assert diagnostics == [
        ("missing_boundary", "$.boundary"),
        ("invalid_endpoint_crs", "$.expected_crs"),
        ("invalid_rule_config", "$.rules[0].config"),
        ("invalid_rule_severity", "$.rules[0].severity"),
        ("invalid_max_distance", "$.rules[1].config.max_distance_m"),
        ("invalid_layer_name", "$.rules[1].config.target_layer"),
        ("missing_required_field", "$.rules[1].config.target_layer"),
    ]


def test_only_a_valid_rule_type_name_triggers_needs() -> None:
    diagnostics = _diagnostics(
        contract(
            rule("lines_within", "within_boundaryy", "{layer: lines}"),
            rule("lines_range", "[coordinate_range]", "{layer: lines}"),
        )
    )

    assert diagnostics == [
        ("unknown_rule_type", "$.rules[0].type"),
        ("unknown_rule_type", "$.rules[1].type"),
    ]
