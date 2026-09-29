from __future__ import annotations

import json
from pathlib import Path

from geolint_core import (
    CancellationToken,
    ExecutionControl,
    Finding,
    ResourceBudget,
    RuleOutcome,
    ValidationResult,
    validate_delivery_package,
)

_PHASE01_LOCAL_MAX_ELAPSED_SECONDS = 600.0


class ContractAccessFailure(Exception):
    """The local Validation Contract bytes could not be captured."""


class DeliveryPackageAccessFailure(Exception):
    """The local Delivery Package bytes could not be captured."""


def run_local_validation(
    delivery_package_path: Path,
    contract_path: Path,
    *,
    cancellation_token: CancellationToken | None = None,
) -> tuple[ValidationResult, bytes]:
    try:
        contract_bytes = contract_path.read_bytes()
    except OSError as error:
        raise ContractAccessFailure("Validation Contract could not be read.") from error
    if not contract_bytes:
        raise ContractAccessFailure("Validation Contract is empty.")
    try:
        delivery_package_bytes = delivery_package_path.read_bytes()
    except OSError as error:
        raise DeliveryPackageAccessFailure("Delivery Package could not be read.") from error
    if not delivery_package_bytes:
        raise DeliveryPackageAccessFailure("Delivery Package is empty.")
    result = validate_delivery_package(
        delivery_package_bytes,
        contract_bytes,
        resource_budget=ResourceBudget.phase01_local_v1(),
        execution_control=ExecutionControl(
            max_elapsed_seconds=_PHASE01_LOCAL_MAX_ELAPSED_SECONDS,
            cancellation_token=cancellation_token,
        ),
    )
    return result, _canonical_json_bytes(result)


def _canonical_json_bytes(result: ValidationResult) -> bytes:
    document = {
        "result_schema_version": result.result_schema_version,
        "verdict": result.verdict.value,
        "provenance": {
            "delivery_package_sha256": result.provenance.delivery_package_sha256,
            "validation_contract_sha256": result.provenance.validation_contract_sha256,
            "engine_version": result.provenance.engine_version,
            "compatibility_fingerprint": result.provenance.compatibility_fingerprint,
            "details": dict(result.provenance.details),
        },
        "rule_outcomes": [_rule_outcome_document(outcome) for outcome in result.rule_outcomes],
        "findings": [_finding_document(finding) for finding in result.findings],
        "summary": dict(result.summary),
    }
    return json.dumps(
        document,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _rule_outcome_document(outcome: RuleOutcome) -> dict[str, object]:
    return {
        "rule_id": outcome.rule_id,
        "status": outcome.status.value,
        "finding_count": outcome.finding_count,
        "root_blocking_finding_ids": list(outcome.root_blocking_finding_ids),
    }


def _finding_document(finding: Finding) -> dict[str, object]:
    return {
        "finding_id": finding.finding_id,
        "rule_id": finding.rule_id,
        "severity": finding.severity.value,
        "message": finding.message,
        "suggested_action": finding.suggested_action,
        "target": dict(finding.target),
        "details": dict(finding.details),
        "diagnostic_geometry": (
            dict(finding.diagnostic_geometry) if finding.diagnostic_geometry is not None else None
        ),
    }
