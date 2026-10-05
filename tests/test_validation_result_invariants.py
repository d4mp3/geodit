"""Public result constructors reject Validation Results that contradict themselves."""

from __future__ import annotations

from dataclasses import fields, replace
from typing import Any

import pytest

from geolint_core import (
    Finding,
    InvalidValidationRequestError,
    LayerTarget,
    ResultProvenance,
    ResultSummary,
    RuleOutcome,
    RuleOutcomeStatus,
    Severity,
    ValidationResult,
    Verdict,
)

_PROVENANCE = ResultProvenance(
    delivery_package_sha256="0" * 64,
    delivery_package_format="geopackage",
    validation_contract_sha256="1" * 64,
    validation_contract_id="reference",
    validation_contract_version="1.0.0",
    validation_contract_schema_version=1,
    geometry_crs="EPSG:2180",
    engine_name="geolint_core",
    engine_version="0.1.0",
    engine_build_sha256="3" * 64,
    compatibility_manifest={},
    compatibility_fingerprint="2" * 64,
)
_ERROR = Finding(
    finding_id="F000001",
    rule_id="layers",
    severity=Severity.ERROR,
    message="Layer 'lines' is missing.",
    suggested_action="Add the missing layer.",
    target=LayerTarget("lines"),
    details={},
)
_WARNING = replace(_ERROR, finding_id="F000002", severity=Severity.WARNING)
_LAYERS = RuleOutcome("layers", RuleOutcomeStatus.COMPLETED, finding_count=2)
_COLUMNS = RuleOutcome(
    "columns", RuleOutcomeStatus.NOT_EVALUATED, root_blocking_finding_ids=("F000001",)
)
_SUMMARY = ResultSummary(
    rules_declared=2,
    rules_completed=1,
    rules_not_evaluated=1,
    findings_total=2,
    findings_blocking=1,
    findings_info=0,
    findings_warning=1,
    findings_error=1,
    findings_critical=0,
)
_CONSISTENT = ValidationResult(
    verdict=Verdict.FAIL,
    provenance=_PROVENANCE,
    rule_outcomes=(_LAYERS, _COLUMNS),
    findings=(_ERROR, _WARNING),
    summary=_SUMMARY,
)


def _rejection(**changes: Any) -> InvalidValidationRequestError:
    with pytest.raises(InvalidValidationRequestError) as error:
        replace(_CONSISTENT, **changes)
    return error.value


def test_a_pass_verdict_with_a_blocking_finding_is_rejected() -> None:
    error = _rejection(verdict=Verdict.PASS)

    assert (error.code, error.details) == (
        "inconsistent_verdict",
        {"verdict": "pass", "findings_blocking": 1},
    )


def test_a_fail_verdict_without_a_blocking_finding_is_rejected() -> None:
    warning_only = replace(_WARNING, finding_id="F000001")
    error = _rejection(
        findings=(warning_only,),
        rule_outcomes=(replace(_LAYERS, finding_count=1),),
        summary=replace(
            _SUMMARY,
            rules_declared=1,
            rules_not_evaluated=0,
            findings_total=1,
            findings_blocking=0,
            findings_error=0,
        ),
    )

    assert (error.code, error.details) == (
        "inconsistent_verdict",
        {"verdict": "fail", "findings_blocking": 0},
    )


@pytest.mark.parametrize(
    ("rule_outcomes", "rule_id", "finding_count", "expected"),
    [
        ((replace(_LAYERS, finding_count=1), _COLUMNS), "layers", 1, 2),
        ((_LAYERS, replace(_COLUMNS, finding_count=1)), "columns", 1, 0),
    ],
)
def test_a_rule_outcome_finding_count_that_does_not_match_its_findings_is_rejected(
    rule_outcomes: tuple[RuleOutcome, ...], rule_id: str, finding_count: int, expected: int
) -> None:
    error = _rejection(rule_outcomes=rule_outcomes)

    assert (error.code, error.details) == (
        "inconsistent_finding_count",
        {"rule_id": rule_id, "finding_count": finding_count, "expected": expected},
    )


@pytest.mark.parametrize(
    "finding_id",
    [
        pytest.param("F000003", id="absent"),
        pytest.param("F000002", id="non_blocking"),
    ],
)
def test_a_root_blocking_finding_id_must_name_a_blocking_finding(finding_id: str) -> None:
    columns = replace(_COLUMNS, root_blocking_finding_ids=("F000001", finding_id))

    error = _rejection(rule_outcomes=(_LAYERS, columns))

    assert (error.code, error.details) == (
        "unknown_root_blocking_finding",
        {"rule_id": "columns", "finding_id": finding_id},
    )


def test_a_rule_with_two_rule_outcomes_is_rejected() -> None:
    error = _rejection(
        rule_outcomes=(_LAYERS, _COLUMNS, _COLUMNS),
        summary=replace(_SUMMARY, rules_declared=3, rules_not_evaluated=2),
    )

    assert (error.code, error.details) == ("duplicate_rule_outcome", {"rule_id": "columns"})


def test_a_finding_of_a_rule_without_a_rule_outcome_is_rejected() -> None:
    error = _rejection(
        rule_outcomes=(replace(_LAYERS, finding_count=1), _COLUMNS),
        findings=(_ERROR, replace(_WARNING, rule_id="undeclared")),
    )

    assert (error.code, error.details) == (
        "undeclared_finding_rule",
        {"finding_id": "F000002", "rule_id": "undeclared"},
    )


def test_findings_out_of_the_declaration_order_of_their_rules_are_rejected() -> None:
    error = _rejection(
        rule_outcomes=(
            replace(_LAYERS, finding_count=1),
            RuleOutcome("columns", RuleOutcomeStatus.COMPLETED, finding_count=1),
        ),
        findings=(replace(_ERROR, rule_id="columns"), _WARNING),
        summary=replace(_SUMMARY, rules_completed=2, rules_not_evaluated=0),
    )

    assert (error.code, error.details) == (
        "finding_out_of_declaration_order",
        {"finding_id": "F000002", "rule_id": "layers"},
    )


@pytest.mark.parametrize("count", [field.name for field in fields(ResultSummary)])
def test_a_summary_count_that_does_not_match_the_result_is_rejected(count: str) -> None:
    expected = getattr(_SUMMARY, count)

    error = _rejection(summary=replace(_SUMMARY, **{count: expected + 1}))

    assert (error.code, error.details) == (
        "inconsistent_summary",
        {"field": count, "value": expected + 1, "expected": expected},
    )
