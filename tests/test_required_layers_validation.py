from __future__ import annotations

from collections.abc import Mapping
from hashlib import sha256

import pytest

from geolint_core import (
    ContractValidationError,
    LayerTarget,
    ResultSummary,
    RuleOutcomeStatus,
    Severity,
    Verdict,
    load_validation_contract,
)
from geolint_core._dataset import _Dataset, _LogicalType, build_dataset, build_field, build_layer
from support.contracts import contract, rule
from support.validation import evaluate


def _dataset_with_layers(*names: str) -> _Dataset:
    return build_dataset(
        *(
            build_layer(
                name, fields=[build_field("value", _LogicalType.STRING, [f"value-{index}"])]
            )
            for index, name in enumerate(names)
        )
    )


def test_missing_required_layers_produce_a_complete_deterministic_result() -> None:
    dataset = _dataset_with_layers("points", "extra")
    contract_bytes = contract(
        rule(
            "lines_required",
            "required_layers",
            "{layers: [lines, points]}",
            suggested_action="Add the missing lines layer.",
        ),
        rule(
            "exact_case_required",
            "required_layers",
            "{layers: [Points]}",
            severity="warning",
            suggested_action="Preserve the declared layer name.",
        ),
    )

    first = evaluate(dataset, contract_bytes)
    second = evaluate(dataset, contract_bytes)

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
        LayerTarget("lines"),
        LayerTarget("Points"),
    )
    assert first.summary == ResultSummary(
        rules_declared=2,
        rules_completed=2,
        rules_not_evaluated=0,
        findings_total=2,
        findings_blocking=1,
        findings_info=0,
        findings_warning=1,
        findings_error=1,
        findings_critical=0,
    )
    provenance = first.provenance
    assert provenance.delivery_package_sha256 == dataset.content_sha256
    assert provenance.delivery_package_format == dataset.format
    assert provenance.validation_contract_sha256 == f"sha256:{sha256(contract_bytes).hexdigest()}"
    assert provenance.validation_contract_schema_version == 1
    assert provenance.validation_contract_id == "phase01-reference"
    assert provenance.validation_contract_version == "1.0.0"
    assert provenance.geometry_crs == "EPSG:2180"


def test_non_blocking_missing_layer_produces_pass_with_a_finding() -> None:
    contract_bytes = contract(
        rule(
            "optional_lookup",
            "required_layers",
            "{layers: [lookup]}",
            severity="warning",
            suggested_action="Add the lookup layer when available.",
        )
    )

    result = evaluate(_dataset_with_layers("points", "extra"), contract_bytes)

    assert result.verdict is Verdict.PASS
    assert len(result.findings) == 1
    assert result.findings[0].severity is Severity.WARNING
    assert result.rule_outcomes[0].finding_count == 1
    assert result.summary == ResultSummary(
        rules_declared=1,
        rules_completed=1,
        rules_not_evaluated=0,
        findings_total=1,
        findings_blocking=0,
        findings_info=0,
        findings_warning=1,
        findings_error=0,
        findings_critical=0,
    )


@pytest.mark.parametrize(
    ("config", "expected_code"),
    [
        ("      {}", "missing_required_field"),
        ("      layers: []", "invalid_rule_config"),
        ("      layers: lines", "invalid_rule_config"),
        ("      layers: [lines, 1]", "invalid_layer_name"),
        ("      layers: [lines, lines]", "duplicate_layer_name"),
        (
            """\
      layers: [lines]
      unexpected: value""",
            "unknown_field",
        ),
    ],
)
def test_invalid_required_layers_config_is_a_contract_validation_failure(
    config: str,
    expected_code: str,
) -> None:
    contract_bytes = contract(
        rule(
            "lines_required",
            "required_layers",
            "\n" + config,
            suggested_action="Add the missing lines layer.",
        )
    )

    with pytest.raises(ContractValidationError) as error:
        load_validation_contract(contract_bytes)

    diagnostics = error.value.details["diagnostics"]
    assert isinstance(diagnostics, tuple)
    assert expected_code in {
        diagnostic["code"] for diagnostic in diagnostics if isinstance(diagnostic, Mapping)
    }
