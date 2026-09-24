from __future__ import annotations

from pathlib import Path

import numpy as np
import pyogrio.raw

from geolint_core import (
    ExecutionControl,
    ResourceBudget,
    RuleOutcomeStatus,
    Severity,
    ValidationResult,
    Verdict,
    validate_delivery_package,
)


def _geopackage_bytes(path: Path, *layer_names: str) -> bytes:
    for index, layer_name in enumerate(layer_names):
        pyogrio.raw.write(
            path,
            None,
            [np.asarray([f"value-{index}"], dtype=object)],
            ["value"],
            layer=layer_name,
            driver="GPKG",
            append=index > 0,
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


def _validate(package_bytes: bytes, contract_bytes: bytes) -> ValidationResult:
    return validate_delivery_package(
        package_bytes,
        contract_bytes,
        resource_budget=ResourceBudget.phase01_local_v1(),
        execution_control=ExecutionControl(max_elapsed_seconds=1.0),
    )


def test_missing_required_layers_produce_a_complete_deterministic_result(
    tmp_path: Path,
) -> None:
    package_bytes = _geopackage_bytes(tmp_path / "source.gpkg", "points", "extra")
    contract_bytes = _contract_bytes(
        """\
  - rule_id: lines_required
    type: required_layers
    severity: error
    suggested_action: Add the missing lines layer.
    config:
      layers: [lines, points]
  - rule_id: exact_case_required
    type: required_layers
    severity: warning
    suggested_action: Preserve the declared layer name.
    config:
      layers: [Points]
"""
    )

    first = _validate(package_bytes, contract_bytes)
    second = _validate(package_bytes, contract_bytes)

    assert first == second
    assert first.verdict is Verdict.FAIL
    assert tuple(outcome.rule_id for outcome in first.rule_outcomes) == (
        "lines_required",
        "exact_case_required",
    )
    assert tuple(outcome.status for outcome in first.rule_outcomes) == (
        RuleOutcomeStatus.COMPLETED,
        RuleOutcomeStatus.COMPLETED,
    )
    assert tuple(outcome.finding_count for outcome in first.rule_outcomes) == (1, 1)
    assert tuple(finding.finding_id for finding in first.findings) == ("F000001", "F000002")
    assert tuple(finding.rule_id for finding in first.findings) == (
        "lines_required",
        "exact_case_required",
    )
    assert tuple(finding.severity for finding in first.findings) == (
        Severity.ERROR,
        Severity.WARNING,
    )
    assert tuple(finding.target for finding in first.findings) == (
        {"kind": "layer", "layer": "lines"},
        {"kind": "layer", "layer": "Points"},
    )
    assert first.summary == {
        "rules_declared": 2,
        "rules_completed": 2,
        "rules_not_evaluated": 0,
        "findings_total": 2,
        "findings_blocking": 1,
        "findings_info": 0,
        "findings_warning": 1,
        "findings_error": 1,
        "findings_critical": 0,
    }


def test_non_blocking_missing_layer_produces_pass_with_a_finding(
    tmp_path: Path,
) -> None:
    package_bytes = _geopackage_bytes(tmp_path / "source.gpkg", "points", "extra")
    contract_bytes = _contract_bytes(
        """\
  - rule_id: optional_lookup
    type: required_layers
    severity: warning
    suggested_action: Add the lookup layer when available.
    config:
      layers: [lookup]
"""
    )

    result = _validate(package_bytes, contract_bytes)

    assert result.verdict is Verdict.PASS
    assert len(result.findings) == 1
    assert result.findings[0].severity is Severity.WARNING
    assert result.rule_outcomes[0].finding_count == 1
    assert result.summary == {
        "rules_declared": 1,
        "rules_completed": 1,
        "rules_not_evaluated": 0,
        "findings_total": 1,
        "findings_blocking": 0,
        "findings_info": 0,
        "findings_warning": 1,
        "findings_error": 0,
        "findings_critical": 0,
    }
