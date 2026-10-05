from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from geolint_core._findings import _CollectedFindings, _FindingHandle
from geolint_core._rule_outcome import RuleOutcomeStatus
from geolint_core._validation_contract._plan import _PlannedRule, _RulePlan
from geolint_core._validation_result import (
    ResultProvenance,
    RuleOutcome,
    ValidationResult,
    summarize,
)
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
    summary = summarize(rule_outcomes, findings)
    return ValidationResult(
        verdict=Verdict.FAIL if summary.findings_blocking else Verdict.PASS,
        provenance=provenance,
        rule_outcomes=rule_outcomes,
        findings=findings,
        summary=summary,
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
