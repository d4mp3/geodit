from __future__ import annotations

from typing import cast

import pytest

from geolint_core import (
    ArtifactGenerationError,
    Finding,
    ResultProvenance,
    RuleOutcome,
    RuleOutcomeStatus,
    Severity,
    ValidationResult,
    Verdict,
    serialize_validation_result_json,
)


def test_public_serializer_emits_complete_canonical_result_bytes() -> None:
    result = ValidationResult(
        result_schema_version=1,
        verdict=Verdict.PASS,
        provenance=ResultProvenance(
            delivery_package_sha256="sha256:package",
            validation_contract_sha256="sha256:contract",
            engine_name="geolint_core",
            engine_version="0.1.0",
            engine_build_sha256="sha256:build",
            compatibility_manifest={"z": 1, "a": "é"},
            compatibility_fingerprint="fingerprint",
            details={"validation_contract_id": "é"},
        ),
        rule_outcomes=(
            RuleOutcome(
                rule_id="one",
                status=RuleOutcomeStatus.COMPLETED,
                finding_count=1,
            ),
        ),
        findings=(
            Finding(
                finding_id="F000001",
                rule_id="one",
                severity=Severity.WARNING,
                message="é and é\n",
                suggested_action='Inspect "value".',
                target={"kind": "feature", "layer": "é", "feature_ref": {"index": 0}},
                details={
                    "tiny": 1e-7,
                    "fixed": 1e-6,
                    "large_fixed": 1e20,
                    "large_exponent": 1e21,
                    "negative_zero": -0.0,
                    "integral_float": 1.0,
                },
                diagnostic_geometry={"type": "Point", "coordinates": (-0.0, 1e-7)},
            ),
        ),
        summary={"findings_total": 1, "findings_blocking": 0},
    )

    expected = (
        '{"findings":[{"details":{"fixed":0.000001,"integral_float":1,'
        '"large_exponent":1e+21,"large_fixed":100000000000000000000,'
        '"negative_zero":0,"tiny":1e-7},"diagnostic_geometry":'
        '{"coordinates":[0,1e-7],"type":"Point"},"finding_id":"F000001",'
        '"message":"é and é\\n","rule_id":"one","severity":"warning",'
        '"suggested_action":"Inspect \\"value\\".","target":{"feature_ref":'
        '{"index":0},"kind":"feature","layer":"é"}}],"provenance":'
        '{"compatibility_fingerprint":"fingerprint","compatibility_manifest":'
        '{"a":"é","z":1},"delivery_package_sha256":"sha256:package",'
        '"details":{"validation_contract_id":"é"},"engine_build_sha256":'
        '"sha256:build","engine_name":"geolint_core","engine_version":"0.1.0",'
        '"validation_contract_sha256":"sha256:contract"},"result_schema_version":1,'
        '"rule_outcomes":[{"finding_count":1,"root_blocking_finding_ids":[],'
        '"rule_id":"one","status":"completed"}],"summary":{"findings_blocking":0,'
        '"findings_total":1},"verdict":"pass"}'
    ).encode()

    assert serialize_validation_result_json(result) == expected


def test_public_serializer_reports_typed_artifact_failure_for_invalid_input() -> None:
    with pytest.raises(ArtifactGenerationError) as error:
        serialize_validation_result_json(cast(ValidationResult, object()))

    assert error.value.artifact_kind == "validation_result_json"
    assert error.value.code == "invalid_validation_result"
