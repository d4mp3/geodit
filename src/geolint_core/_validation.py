from __future__ import annotations

from hashlib import sha256
from typing import cast

from geolint_core import (
    Finding,
    ResultProvenance,
    RuleOutcome,
    RuleOutcomeStatus,
    Severity,
    TechnicalFailure,
    ValidationResult,
    Verdict,
    __version__,
)
from geolint_core._contracts import _ValidationContract
from geolint_core._ingestion import _DeliverySnapshot

_BLOCKING_SEVERITIES = frozenset({Severity.ERROR, Severity.CRITICAL})
_ENGINE_COMPATIBILITY_FINGERPRINT = sha256(
    f"geolint_core:{__version__}".encode()
).hexdigest()


def evaluate_required_layers(
    contract: _ValidationContract,
    delivery: _DeliverySnapshot,
    *,
    delivery_package_bytes: bytes,
    validation_contract_bytes: bytes,
) -> ValidationResult:
    """Evaluate the walking-skeleton Rule catalog and finalize one complete result."""

    available_layers = {layer.name for layer in delivery.layers}
    finding_drafts: list[tuple[str, Severity, str, str]] = []
    finding_counts: list[int] = []

    for rule in contract.rules:
        if rule.type != "required_layers":
            raise TechnicalFailure(
                "validation_engine_unimplemented",
                f"Rule type '{rule.type}' is not implemented yet.",
            )
        configured_layers = rule.config.get("layers")
        if not isinstance(configured_layers, tuple) or not all(
            isinstance(layer, str) for layer in configured_layers
        ):
            raise TechnicalFailure(
                "validation_engine_internal_error",
                "The required_layers Rule configuration was not compiled correctly.",
            )
        missing_layers = sorted(
            (
                layer
                for layer in cast(tuple[str, ...], configured_layers)
                if layer not in available_layers
            ),
            key=lambda layer: layer.encode("utf-8"),
        )
        severity = Severity(rule.severity)
        finding_counts.append(len(missing_layers))
        finding_drafts.extend(
            (rule.rule_id, severity, rule.suggested_action, layer)
            for layer in missing_layers
        )

    findings = tuple(
        Finding(
            finding_id=f"F{index:06d}",
            rule_id=rule_id,
            severity=severity,
            message=f"Required layer '{layer}' is missing.",
            suggested_action=suggested_action,
            target={"kind": "layer", "layer": layer},
            details={"layer": layer},
        )
        for index, (rule_id, severity, suggested_action, layer) in enumerate(
            finding_drafts,
            start=1,
        )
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
        severity: sum(finding.severity is severity for finding in findings)
        for severity in Severity
    }
    blocking_count = sum(severity_counts[severity] for severity in _BLOCKING_SEVERITIES)

    return ValidationResult(
        result_schema_version=1,
        verdict=Verdict.PASS if blocking_count == 0 else Verdict.FAIL,
        provenance=ResultProvenance(
            delivery_package_sha256=sha256(delivery_package_bytes).hexdigest(),
            validation_contract_sha256=sha256(validation_contract_bytes).hexdigest(),
            engine_version=__version__,
            compatibility_fingerprint=_ENGINE_COMPATIBILITY_FINGERPRINT,
            details={
                "delivery_package_format": delivery.format,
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
