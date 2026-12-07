from __future__ import annotations

import sqlite3
from collections.abc import MutableMapping
from contextlib import closing
from dataclasses import FrozenInstanceError, replace
from math import copysign
from pathlib import Path
from typing import cast

import pytest

from geodit_core import (
    ArtifactGenerationError,
    ExecutionControl,
    ExecutionProfile,
    Finding,
    InvalidValidationRequestError,
    LayerTarget,
    Point,
    ResourceBudget,
    ResultProvenance,
    ResultSummary,
    RuleOutcome,
    RuleOutcomeStatus,
    Severity,
    TechnicalFailure,
    ValidationContract,
    ValidationResult,
    Verdict,
    load_validation_contract,
    serialize_validation_result_json,
    validate_dataset_artifact,
)
from support.contracts import contract, rule
from support.dataset_artifacts import Layer, geopackage
from support.validation import DEADLINE_SECONDS, validate


@pytest.fixture
def checked_contract(valid_contract_bytes: bytes) -> ValidationContract:
    return load_validation_contract(valid_contract_bytes)


def test_package_root_exports_public_validation_boundary() -> None:
    budget = ResourceBudget.phase01_local_v1()
    control = ExecutionControl(max_elapsed_seconds=1.0)

    artifact_error = ArtifactGenerationError(
        "artifact_writer_failed",
        "Artifact generation failed.",
        artifact_kind="findings_geopackage",
        details={"artifact": "findings.gpkg"},
    )

    assert isinstance(budget, ResourceBudget)
    assert isinstance(control, ExecutionControl)
    assert artifact_error.code == "artifact_writer_failed"
    assert artifact_error.artifact_kind == "findings_geopackage"
    assert validate_dataset_artifact.__name__ == "validate_dataset_artifact"
    with pytest.raises(TypeError):
        cast(MutableMapping[str, object], artifact_error.details)["artifact"] = "result.json"


def test_every_severity_declares_whether_it_blocks_the_verdict() -> None:
    expected = {
        Severity.INFO: False,
        Severity.WARNING: False,
        Severity.ERROR: True,
        Severity.CRITICAL: True,
    }

    assert {severity: severity.is_blocking for severity in Severity} == expected


def test_invalid_dataset_artifact_bytes_are_rejected_as_invalid_request(
    checked_contract: ValidationContract,
) -> None:
    with pytest.raises(InvalidValidationRequestError) as error:
        validate_dataset_artifact(
            b"",
            checked_contract,
            resource_budget=ResourceBudget.phase01_local_v1(),
            execution_control=ExecutionControl(max_elapsed_seconds=1.0),
        )

    assert error.value.code == "invalid_dataset_artifact_bytes"


@pytest.mark.parametrize(
    "unchecked",
    [contract(rule("lines_required", "required_layers", "{layers: [lines]}")), b"", None],
    ids=["valid-contract-bytes", "empty-bytes", "none"],
)
def test_only_a_checked_validation_contract_is_accepted(unchecked: object) -> None:
    with pytest.raises(InvalidValidationRequestError) as error:
        validate_dataset_artifact(
            b"PK\x03\x04",
            cast(ValidationContract, unchecked),
            resource_budget=ResourceBudget.phase01_local_v1(),
            execution_control=ExecutionControl(max_elapsed_seconds=1.0),
        )

    assert error.value.code == "invalid_validation_contract"
    assert error.value.details == {"field": "validation_contract"}


def test_non_bytes_inputs_are_rejected_as_invalid_request(
    checked_contract: ValidationContract,
) -> None:
    with pytest.raises(InvalidValidationRequestError) as error:
        validate_dataset_artifact(
            bytearray(b"PK\x03\x04"),  # type: ignore[arg-type]
            checked_contract,
            resource_budget=ResourceBudget.phase01_local_v1(),
            execution_control=ExecutionControl(max_elapsed_seconds=1.0),
        )

    assert error.value.code == "invalid_dataset_artifact_bytes"


def test_invalid_request_control_objects_are_rejected_at_boundary(
    checked_contract: ValidationContract,
) -> None:
    with pytest.raises(InvalidValidationRequestError) as budget_error:
        validate_dataset_artifact(
            b"PK\x03\x04",
            checked_contract,
            resource_budget="not a resource budget",  # type: ignore[arg-type]
            execution_control=ExecutionControl(max_elapsed_seconds=1.0),
        )
    with pytest.raises(InvalidValidationRequestError) as control_error:
        validate_dataset_artifact(
            b"PK\x03\x04",
            checked_contract,
            resource_budget=ResourceBudget.phase01_local_v1(),
            execution_control="not execution control",  # type: ignore[arg-type]
        )

    assert budget_error.value.code == "invalid_resource_budget"
    assert control_error.value.code == "invalid_execution_control"


def test_one_checked_contract_validates_many_dataset_artifacts_like_a_fresh_load(
    tmp_path: Path, valid_contract_bytes: bytes
) -> None:
    lines = Layer("lines", {"value": ["value"]})
    points = Layer("points", {"value": ["value"]})
    artifacts = (
        geopackage(tmp_path / "lines.gpkg", lines),
        geopackage(tmp_path / "points.gpkg", points),
    )
    checked = load_validation_contract(valid_contract_bytes)

    def validate_against(contract: ValidationContract, artifact: bytes) -> ValidationResult:
        return validate_dataset_artifact(
            artifact,
            contract,
            resource_budget=ResourceBudget.phase01_local_v1(),
            execution_control=ExecutionControl(DEADLINE_SECONDS),
        )

    reused = [validate_against(checked, artifact) for artifact in artifacts]
    fresh = [
        validate_against(load_validation_contract(valid_contract_bytes), artifact)
        for artifact in artifacts
    ]

    assert [result.verdict for result in reused] == [Verdict.PASS, Verdict.FAIL]
    assert reused == fresh
    assert [serialize_validation_result_json(result) for result in reused] == [
        serialize_validation_result_json(result) for result in fresh
    ]
    assert {result.provenance.validation_contract_sha256 for result in reused} == {
        checked.content_sha256
    }


def test_invalid_resource_budget_values_are_rejected_as_invalid_request() -> None:
    with pytest.raises(InvalidValidationRequestError) as error:
        ResourceBudget(
            max_source_bytes=0,
            max_archive_entries=1,
            max_archive_uncompressed_bytes=1,
            max_layers=1,
            max_fields_per_layer=1,
            max_features_per_layer=1,
            max_total_features=1,
            max_coordinates_per_feature=1,
            max_total_coordinates=1,
            max_variable_width_value_bytes=1,
            max_total_variable_width_bytes=1,
            max_findings=1,
            max_spatial_candidate_pairs_per_rule=1,
            max_total_spatial_candidate_pairs=1,
        )

    assert error.value.code == "invalid_resource_budget"


@pytest.mark.parametrize(
    ("per_item", "total"),
    [
        ("max_features_per_layer", "max_total_features"),
        ("max_coordinates_per_feature", "max_total_coordinates"),
        ("max_variable_width_value_bytes", "max_total_variable_width_bytes"),
        ("max_spatial_candidate_pairs_per_rule", "max_total_spatial_candidate_pairs"),
    ],
)
def test_resource_budget_per_item_limit_may_equal_but_not_exceed_its_total(
    per_item: str, total: str
) -> None:
    baseline = ResourceBudget.phase01_local_v1()

    equal = replace(baseline, **{per_item: 7, total: 7})
    with pytest.raises(InvalidValidationRequestError) as error:
        replace(baseline, **{per_item: 8, total: 7})

    assert (getattr(equal, per_item), getattr(equal, total)) == (7, 7)
    assert error.value.code == "inconsistent_resource_budget"
    assert error.value.details == {
        "field": per_item,
        "value": 8,
        "total_field": total,
        "total_value": 7,
    }


def test_default_execution_profile_is_the_named_baseline_budget_with_a_600_second_deadline() -> (
    None
):
    profile = ExecutionProfile.default()

    assert profile.resource_budget == ResourceBudget.phase01_local_v1()
    assert profile.execution_control == ExecutionControl(max_elapsed_seconds=600)


def test_invalid_execution_control_values_are_rejected_as_invalid_request() -> None:
    with pytest.raises(InvalidValidationRequestError) as error:
        ExecutionControl(max_elapsed_seconds=0.0)

    assert error.value.code == "invalid_execution_control"


@pytest.mark.parametrize("coordinate", [float("inf"), float("-inf"), float("nan")])
def test_diagnostic_points_reject_non_finite_coordinates(coordinate: float) -> None:
    with pytest.raises(InvalidValidationRequestError) as error:
        Point(0.0, coordinate)

    assert error.value.code == "invalid_result_value"


def test_diagnostic_points_normalise_negative_zero() -> None:
    point = Point(-0.0, -0.0)

    assert (copysign(1.0, point.x), copysign(1.0, point.y)) == (1.0, 1.0)


def test_public_values_are_immutable_through_supported_interfaces() -> None:
    provenance = ResultProvenance(
        dataset_artifact_sha256="0" * 64,
        dataset_artifact_format="geopackage",
        validation_contract_sha256="1" * 64,
        validation_contract_id="reference",
        validation_contract_version="1.0.0",
        validation_contract_schema_version=1,
        geometry_crs="EPSG:2180",
        engine_name="geodit_core",
        engine_version="0.1.0",
        engine_build_sha256="3" * 64,
        compatibility_manifest={"engine": {"version": "0.1.0"}},
        compatibility_fingerprint="2" * 64,
    )
    finding = Finding(
        finding_id="F000001",
        rule_id="required_layers",
        severity=Severity.ERROR,
        message="Layer 'lines' is missing.",
        suggested_action="Add the missing layer.",
        target=LayerTarget("lines"),
        details={"layer": "lines", "observed_value": {"display": "example"}},
    )
    outcome = RuleOutcome(
        rule_id="required_layers",
        status=RuleOutcomeStatus.COMPLETED,
        finding_count=1,
    )
    result = ValidationResult(
        verdict=Verdict.FAIL,
        provenance=provenance,
        rule_outcomes=(outcome,),
        findings=(finding,),
        summary=ResultSummary(
            rules_declared=1,
            rules_completed=1,
            rules_not_evaluated=0,
            findings_total=1,
            findings_blocking=1,
            findings_info=0,
            findings_warning=0,
            findings_error=1,
            findings_critical=0,
        ),
    )

    # Dynamic attribute lookup and type casting verify runtime immutability invariants
    # without triggering strict static type-checker (mypy) errors.
    verdict_attribute, count_attribute, layer_attribute = "verdict", "findings_error", "layer"
    with pytest.raises(FrozenInstanceError):
        setattr(result, verdict_attribute, Verdict.PASS)
    with pytest.raises(FrozenInstanceError):
        setattr(result.summary, count_attribute, 2)
    with pytest.raises(FrozenInstanceError):
        setattr(finding.target, layer_attribute, "points")
    with pytest.raises(TypeError):
        cast(MutableMapping[str, object], finding.details)["layer"] = "points"
    with pytest.raises(TypeError):
        cast(MutableMapping[str, object], finding.details["observed_value"])["display"] = "changed"
    with pytest.raises(TypeError):
        cast(MutableMapping[str, object], provenance.compatibility_manifest["engine"])[
            "version"
        ] = "changed"

    assert result.rule_outcomes == (outcome,)
    assert result.findings == (finding,)


def test_unsupported_dataset_artifact_content_is_rejected(
    valid_contract_bytes: bytes,
) -> None:
    with pytest.raises(TechnicalFailure) as error:
        validate(
            # Fails magic header check before any filesystem extraction.
            b"not a supported package yet",
            valid_contract_bytes,
        )

    assert error.value.code == "unsupported_dataset_artifact_format"


def test_malformed_geopackage_content_is_rejected_atomically(
    valid_contract_bytes: bytes,
) -> None:
    with pytest.raises(TechnicalFailure) as error:
        validate(
            # Valid SQLite header, but corrupt payload fails full package ingestion.
            b"SQLite format 3\x00not a database",
            valid_contract_bytes,
        )

    assert error.value.code == "dataset_artifact_unreadable"


def test_plain_sqlite_content_is_not_detected_as_geopackage(
    tmp_path: Path,
    valid_contract_bytes: bytes,
) -> None:
    database_path = tmp_path / "plain.sqlite"
    with closing(sqlite3.connect(database_path)) as connection, connection:
        connection.execute("CREATE TABLE records (value TEXT)")
    package_bytes = database_path.read_bytes()

    with pytest.raises(TechnicalFailure) as error:
        validate(
            package_bytes,
            valid_contract_bytes,
        )

    assert error.value.code == "unsupported_dataset_artifact_format"
