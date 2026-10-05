from __future__ import annotations

import json
from collections.abc import Mapping
from decimal import Decimal
from math import isfinite

from geolint_core._errors import ArtifactGenerationError
from geolint_core._validation_result import Finding, RuleOutcome, ValidationResult


def serialize_validation_result_json(result: ValidationResult) -> bytes:
    """Serialize a complete Validation Result as canonical UTF-8 JSON bytes."""

    if not isinstance(result, ValidationResult):
        raise ArtifactGenerationError(
            "invalid_validation_result",
            "A completed Validation Result is required.",
            artifact_kind="validation_result_json",
        )
    document = {
        "result_schema_version": result.result_schema_version,
        "verdict": result.verdict.value,
        "provenance": {
            "delivery_package_sha256": result.provenance.delivery_package_sha256,
            "validation_contract_sha256": result.provenance.validation_contract_sha256,
            "engine_name": result.provenance.engine_name,
            "engine_version": result.provenance.engine_version,
            "engine_build_sha256": result.provenance.engine_build_sha256,
            "compatibility_manifest": result.provenance.compatibility_manifest,
            "compatibility_fingerprint": result.provenance.compatibility_fingerprint,
            "details": result.provenance.details,
        },
        "rule_outcomes": [_rule_outcome_document(outcome) for outcome in result.rule_outcomes],
        "findings": [_finding_document(finding) for finding in result.findings],
        "summary": result.summary,
    }
    try:
        return canonical_json_bytes(document)
    except (TypeError, ValueError, UnicodeError) as error:
        raise ArtifactGenerationError(
            "invalid_result_value",
            "The Validation Result cannot be serialized as JSON.",
            artifact_kind="validation_result_json",
        ) from error


def _rule_outcome_document(outcome: RuleOutcome) -> dict[str, object]:
    return {
        "rule_id": outcome.rule_id,
        "status": outcome.status.value,
        "finding_count": outcome.finding_count,
        "root_blocking_finding_ids": outcome.root_blocking_finding_ids,
    }


def _finding_document(finding: Finding) -> dict[str, object]:
    return {
        "finding_id": finding.finding_id,
        "rule_id": finding.rule_id,
        "severity": finding.severity.value,
        "message": finding.message,
        "suggested_action": finding.suggested_action,
        "target": finding.target,
        "details": finding.details,
        "diagnostic_geometry": finding.diagnostic_geometry,
    }


def canonical_json_bytes(value: object) -> bytes:
    if value is None:
        return b"null"
    if isinstance(value, bool):
        return b"true" if value else b"false"
    if isinstance(value, int):
        return str(value).encode("ascii")
    if isinstance(value, float):
        if not isfinite(value):
            raise ValueError("Canonical JSON requires finite numbers.")
        if value == 0.0:
            return b"0"
        decimal = Decimal(repr(value))
        if 1e-6 <= abs(value) < 1e21:
            fixed = format(decimal, "f")
            if "." in fixed:
                fixed = fixed.rstrip("0").rstrip(".")
            return fixed.encode("ascii")
        mantissa, exponent = format(decimal.normalize(), "e").split("e")
        return f"{mantissa}e{int(exponent):+d}".encode("ascii")
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False).encode("utf-8")
    if isinstance(value, tuple | list):
        return b"[" + b",".join(canonical_json_bytes(item) for item in value) + b"]"
    if isinstance(value, Mapping):
        if not all(isinstance(key, str) for key in value):
            raise TypeError("Canonical JSON object keys must be strings.")
        members = (
            canonical_json_bytes(key) + b":" + canonical_json_bytes(item)
            for key, item in sorted(value.items(), key=lambda pair: pair[0].encode("utf-8"))
        )
        return b"{" + b",".join(members) + b"}"
    raise TypeError("Canonical JSON value has an unsupported type.")
