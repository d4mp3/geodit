from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256

from geolint_core import (
    Finding,
    ResourceBudget,
    ResultProvenance,
    RuleOutcome,
    RuleOutcomeStatus,
    Severity,
    TechnicalFailure,
    ValidationResult,
    Verdict,
    __version__,
)
from geolint_core._contracts import (
    _RequiredLayersRule,
    _ValidationContract,
)
from geolint_core._ingestion import _DeliverySnapshot

_BLOCKING_SEVERITIES = frozenset({Severity.ERROR, Severity.CRITICAL})
_ENGINE_COMPATIBILITY_FINGERPRINT = sha256(f"geolint_core:{__version__}".encode()).hexdigest()


@dataclass(frozen=True)
class _FindingDraft:
    rule_id: str
    severity: Severity
    suggested_action: str
    layer: str


def evaluate_required_layers(
    contract: _ValidationContract,
    package_snapshot: _DeliverySnapshot,
    *,
    delivery_package_bytes: bytes,
    validation_contract_bytes: bytes,
    resource_budget: ResourceBudget,
) -> ValidationResult:
    available_layers = {layer.name for layer in package_snapshot.layers}
    finding_drafts: list[_FindingDraft] = []
    finding_counts: list[int] = []

    for rule in contract.rules:
        if not isinstance(rule, _RequiredLayersRule):
            raise TechnicalFailure(
                "validation_engine_unimplemented",
                f"Rule type '{rule.rule_type}' is not implemented yet.",
            )
        missing_layers = sorted(
            (layer for layer in rule.layers if layer not in available_layers),
            key=lambda layer: layer.encode("utf-8"),
        )
        finding_counts.append(len(missing_layers))
        for layer in missing_layers:
            if len(finding_drafts) >= resource_budget.max_findings:
                raise TechnicalFailure(
                    "validation_work_limit_exceeded",
                    "Validation exceeds the configured Finding limit.",
                )
            finding_drafts.append(
                _FindingDraft(
                    rule_id=rule.rule_id,
                    severity=rule.severity,
                    suggested_action=rule.suggested_action,
                    layer=layer,
                )
            )

    findings = tuple(
        Finding(
            finding_id=f"F{index:06d}",
            rule_id=draft.rule_id,
            severity=draft.severity,
            message=f"Required layer '{draft.layer}' is missing.",
            suggested_action=draft.suggested_action,
            target={"kind": "layer", "layer": draft.layer},
            details={"layer": draft.layer},
        )
        for index, draft in enumerate(finding_drafts, start=1)
    )
    rule_outcomes = tuple(
        RuleOutcome(
            rule_id=rule.rule_id,
            status=RuleOutcomeStatus.COMPLETED,
            finding_count=finding_count,
        )
        for rule, finding_count in zip(contract.rules, finding_counts, strict=True)
    )
    severity_counts = {
        severity: sum(finding.severity is severity for finding in findings) for severity in Severity
    }
    blocking_count = sum(severity_counts[severity] for severity in _BLOCKING_SEVERITIES)

    return ValidationResult(
        result_schema_version=1,
        verdict=Verdict.PASS if blocking_count == 0 else Verdict.FAIL,
        provenance=ResultProvenance(
            delivery_package_sha256=f"sha256:{sha256(delivery_package_bytes).hexdigest()}",
            validation_contract_sha256=f"sha256:{sha256(validation_contract_bytes).hexdigest()}",
            engine_version=__version__,
            compatibility_fingerprint=_ENGINE_COMPATIBILITY_FINGERPRINT,
            details={
                "delivery_package_format": package_snapshot.format,
                "validation_contract_schema_version": contract.schema_version,
                "validation_contract_id": contract.contract_id,
                "validation_contract_version": contract.contract_version,
                "geometry_crs": contract.expected_crs,
            },
        ),
        rule_outcomes=rule_outcomes,
        findings=findings,
        summary={
            "rules_declared": len(rule_outcomes),
            "rules_completed": len(rule_outcomes),
            "rules_not_evaluated": 0,
            "findings_total": len(findings),
            "findings_blocking": blocking_count,
            "findings_info": severity_counts[Severity.INFO],
            "findings_warning": severity_counts[Severity.WARNING],
            "findings_error": severity_counts[Severity.ERROR],
            "findings_critical": severity_counts[Severity.CRITICAL],
        },
    )
