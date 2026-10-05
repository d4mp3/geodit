from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from geolint_core._findings import _CollectedFindings, _FindingHandle
from geolint_core._rule_outcome import RuleOutcomeStatus
from geolint_core._severity import Severity
from geolint_core._validation_contract._plan import _PlannedRule, _RulePlan
from geolint_core._validation_result import ResultProvenance, RuleOutcome, ValidationResult
from geolint_core._verdict import Verdict


@dataclass(frozen=True)
class _OutcomeDraft:
    status: RuleOutcomeStatus
    root_references: tuple[_FindingHandle, ...] = ()


@dataclass(frozen=True)
class _RulePlanEvaluation:
    outcomes: Mapping[int, _OutcomeDraft]
    collected_findings: _CollectedFindings


def assemble_validation_result(
    plan: _RulePlan,
    evaluation: _RulePlanEvaluation,
    provenance: ResultProvenance,
) -> ValidationResult:
    collected = evaluation.collected_findings
    findings = collected.findings
    rule_outcomes = tuple(
        _finalize_outcome(rule, evaluation.outcomes[rule.declaration_index], collected)
        for rule in plan.declaration_order
    )
    severity_counts = {
        severity: sum(finding.severity is severity for finding in findings) for severity in Severity
    }
    blocking_count = sum(
        count for severity, count in severity_counts.items() if severity.is_blocking
    )
    not_evaluated_count = sum(
        outcome.status is RuleOutcomeStatus.NOT_EVALUATED for outcome in rule_outcomes
    )
    return ValidationResult(
        result_schema_version=1,
        verdict=Verdict.PASS if blocking_count == 0 else Verdict.FAIL,
        provenance=provenance,
        rule_outcomes=rule_outcomes,
        findings=findings,
        summary={
            "rules_declared": len(rule_outcomes),
            "rules_completed": len(rule_outcomes) - not_evaluated_count,
            "rules_not_evaluated": not_evaluated_count,
            "findings_total": len(findings),
            "findings_blocking": blocking_count,
            "findings_info": severity_counts[Severity.INFO],
            "findings_warning": severity_counts[Severity.WARNING],
            "findings_error": severity_counts[Severity.ERROR],
            "findings_critical": severity_counts[Severity.CRITICAL],
        },
    )


def _finalize_outcome(
    rule: _PlannedRule,
    draft: _OutcomeDraft,
    collected: _CollectedFindings,
) -> RuleOutcome:
    if draft.status is RuleOutcomeStatus.COMPLETED:
        return RuleOutcome(
            rule_id=rule.declaration.header.rule_id,
            status=draft.status,
            finding_count=collected.finding_count(rule.declaration_index),
        )
    return RuleOutcome(
        rule_id=rule.declaration.header.rule_id,
        status=draft.status,
        root_blocking_finding_ids=collected.ids_of(draft.root_references),
    )
