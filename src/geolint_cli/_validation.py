from __future__ import annotations

import json
from collections.abc import Mapping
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
            "engine_name": result.provenance.engine_name,
            "engine_version": result.provenance.engine_version,
            "engine_build_sha256": result.provenance.engine_build_sha256,
            "compatibility_manifest": _json_value(result.provenance.compatibility_manifest),
            "compatibility_fingerprint": result.provenance.compatibility_fingerprint,
            "details": _json_value(result.provenance.details),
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
        "target": _json_value(finding.target),
        "details": _json_value(finding.details),
        "diagnostic_geometry": (
            _json_value(finding.diagnostic_geometry)
            if finding.diagnostic_geometry is not None
            else None
        ),
    }


def _json_value(value: object) -> object:
    if isinstance(value, Mapping):
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_json_value(item) for item in value]
    return value
