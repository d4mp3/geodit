from __future__ import annotations

import json
from typing import cast

import pytest

from geolint_core import (
    ArtifactGenerationError,
    DatasetTarget,
    FeatureTarget,
    FieldTarget,
    Finding,
    Point,
    ResultProvenance,
    ResultSummary,
    RuleOutcome,
    RuleOutcomeStatus,
    Severity,
    SourceType,
    ValidationResult,
    Verdict,
    serialize_validation_result_json,
)


def test_public_serializer_emits_complete_canonical_result_bytes() -> None:
    result = ValidationResult(
        verdict=Verdict.PASS,
        provenance=ResultProvenance(
            dataset_artifact_sha256="sha256:dataset",
            dataset_artifact_format="geopackage",
            validation_contract_sha256="sha256:contract",
            validation_contract_id="é",
            validation_contract_version="1.0.0",
            validation_contract_schema_version=1,
            geometry_crs="EPSG:2180",
            engine_name="geolint_core",
            engine_version="0.1.0",
            engine_build_sha256="sha256:build",
            compatibility_manifest={"z": 1, "a": "é"},
            compatibility_fingerprint="fingerprint",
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
                target=FeatureTarget("é", 0),
                details={
                    "tiny": 1e-7,
                    "fixed": 1e-6,
                    "large_fixed": 1e20,
                    "large_exponent": 1e21,
                    "negative_zero": -0.0,
                    "integral_float": 1.0,
                },
                diagnostic_geometry=Point(-0.0, 1e-7),
            ),
        ),
        summary=ResultSummary(
            rules_declared=1,
            rules_completed=1,
            rules_not_evaluated=0,
            findings_total=1,
            findings_blocking=0,
            findings_info=0,
            findings_warning=1,
            findings_error=0,
            findings_critical=0,
        ),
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
        '{"a":"é","z":1},"dataset_artifact_sha256":"sha256:dataset",'
        '"details":{"dataset_artifact_format":"geopackage","geometry_crs":"EPSG:2180",'
        '"validation_contract_id":"é","validation_contract_schema_version":1,'
        '"validation_contract_version":"1.0.0"},"engine_build_sha256":'
        '"sha256:build","engine_name":"geolint_core","engine_version":"0.1.0",'
        '"validation_contract_sha256":"sha256:contract"},"result_schema_version":2,'
        '"rule_outcomes":[{"finding_count":1,"root_blocking_finding_ids":[],'
        '"rule_id":"one","status":"completed"}],"summary":{"findings_blocking":0,'
        '"findings_critical":0,"findings_error":0,"findings_info":0,"findings_total":1,'
        '"findings_warning":1,"rules_completed":1,"rules_declared":1,'
        '"rules_not_evaluated":0},"verdict":"pass"}'
    ).encode()

    assert serialize_validation_result_json(result) == expected


def test_findings_target_the_dataset_and_name_source_types_in_the_artifact_format() -> None:
    provenance = ResultProvenance(
        dataset_artifact_sha256="sha256:dataset",
        dataset_artifact_format="geoparquet",
        validation_contract_sha256="sha256:contract",
        validation_contract_id="contract",
        validation_contract_version="1.0.0",
        validation_contract_schema_version=1,
        geometry_crs="EPSG:2180",
        engine_name="geolint_core",
        engine_version="0.2.0",
        engine_build_sha256="sha256:build",
        compatibility_manifest={},
        compatibility_fingerprint="fingerprint",
    )
    findings = (
        Finding(
            finding_id="F000001",
            rule_id="one",
            severity=Severity.WARNING,
            message="About the Dataset.",
            suggested_action="Inspect it.",
            target=DatasetTarget(),
            details={},
        ),
        Finding(
            finding_id="F000002",
            rule_id="one",
            severity=Severity.WARNING,
            message="About a field.",
            suggested_action="Inspect it.",
            target=FieldTarget("records", "value"),
            details={
                "layer": "records",
                "field": "value",
                "expected_type": "integer",
                "actual_type": "real",
                "actual_source_type": SourceType("double", None),
            },
        ),
    )
    result = ValidationResult(
        verdict=Verdict.PASS,
        provenance=provenance,
        rule_outcomes=(RuleOutcome("one", RuleOutcomeStatus.COMPLETED, finding_count=2),),
        findings=findings,
        summary=ResultSummary(
            rules_declared=1,
            rules_completed=1,
            rules_not_evaluated=0,
            findings_total=2,
            findings_blocking=0,
            findings_info=0,
            findings_warning=2,
            findings_error=0,
            findings_critical=0,
        ),
    )

    document = json.loads(serialize_validation_result_json(result))

    assert document["provenance"]["details"]["dataset_artifact_format"] == "geoparquet"
    assert [finding["target"] for finding in document["findings"]] == [
        {"kind": "dataset"},
        {"kind": "field", "layer": "records", "field": "value"},
    ]
    assert document["findings"][1]["details"] == {
        "layer": "records",
        "field": "value",
        "expected_type": "integer",
        "actual_type": "real",
        "actual_source_type": {"name": "double", "subtype": None},
    }


def test_public_serializer_reports_typed_artifact_failure_for_invalid_input() -> None:
    with pytest.raises(ArtifactGenerationError) as error:
        serialize_validation_result_json(cast(ValidationResult, object()))

    assert error.value.artifact_kind == "validation_result_json"
    assert error.value.code == "invalid_validation_result"
