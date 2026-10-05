"""Deterministic validation engine shared by GeoLint CLI and workers."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import BinaryIO

from geolint_core import _publication
from geolint_core._errors import (
    ArtifactGenerationError,
    ContractValidationError,
    InvalidValidationRequestError,
)
from geolint_core._execution_profile import (
    CancellationToken,
    ExecutionControl,
    ExecutionProfile,
    ResourceBudget,
)
from geolint_core._publication import CommitState, PublicationPlan
from geolint_core._rule_outcome import RuleOutcomeStatus
from geolint_core._severity import Severity
from geolint_core._source_type import SourceType
from geolint_core._technical_failure import (
    TechnicalFailure,
    TechnicalFailureCategory,
    unexpected_failure,
)
from geolint_core._validation_contract import ValidationContract
from geolint_core._validation_result import (
    DatasetTarget,
    FeatureTarget,
    FieldTarget,
    Finding,
    FindingTarget,
    LayerTarget,
    Point,
    ResultProvenance,
    ResultSummary,
    RuleOutcome,
    ValidationResult,
)
from geolint_core._verdict import Verdict
from geolint_core._version import __version__


def load_validation_contract(validation_contract_bytes: bytes) -> ValidationContract:
    """Load and check Validation Contract bytes, or raise ContractValidationError."""

    _validate_request_bytes(
        validation_contract_bytes,
        field_name="validation_contract_bytes",
        code="invalid_validation_contract_bytes",
    )
    try:
        from geolint_core._validation_contract._loading import check_validation_contract

        return check_validation_contract(validation_contract_bytes)
    except ContractValidationError:
        raise
    except Exception as error:
        raise unexpected_failure(error) from error


def validate_delivery_package(
    delivery_package_bytes: bytes,
    validation_contract: ValidationContract,
    *,
    resource_budget: ResourceBudget,
    execution_control: ExecutionControl,
) -> ValidationResult:
    """Validate immutable Delivery Package bytes against a checked Validation Contract."""

    _validate_request_bytes(
        delivery_package_bytes,
        field_name="delivery_package_bytes",
        code="invalid_delivery_package_bytes",
    )
    if not isinstance(validation_contract, ValidationContract):
        raise InvalidValidationRequestError(
            "invalid_validation_contract",
            "validation_contract must be a ValidationContract from load_validation_contract.",
            details={"field": "validation_contract"},
        )
    if not isinstance(resource_budget, ResourceBudget):
        raise InvalidValidationRequestError(
            "invalid_resource_budget",
            "resource_budget must be a ResourceBudget instance.",
            details={"field": "resource_budget"},
        )
    if not isinstance(execution_control, ExecutionControl):
        raise InvalidValidationRequestError(
            "invalid_execution_control",
            "execution_control must be an ExecutionControl instance.",
            details={"field": "execution_control"},
        )

    try:
        # Lazy imports keep the public entrypoint lightweight and isolate C-extension modules.
        from geolint_core._dataset_artifact import read_metered_dataset_artifact
        from geolint_core._metering import _Meter
        from geolint_core._validation import evaluate_dataset

        meter = _Meter(resource_budget, execution_control)
        dataset = read_metered_dataset_artifact(delivery_package_bytes, meter)
        return evaluate_dataset(validation_contract, dataset, meter=meter)
    except TechnicalFailure:
        raise
    except Exception as error:
        raise unexpected_failure(error) from error


def _validate_request_bytes(value: bytes, *, field_name: str, code: str) -> None:
    if not isinstance(value, bytes) or len(value) == 0:
        raise InvalidValidationRequestError(
            code,
            f"{field_name} must be non-empty immutable bytes.",
            details={"field": field_name},
        )


def serialize_validation_result_json(result: ValidationResult) -> bytes:
    """Serialize a completed Validation Result as canonical UTF-8 JSON bytes."""

    from geolint_core._result_schema import _ResultProjection

    return _ResultProjection(result).canonical_json


def plan_publication(
    json_destination: str | Path | BinaryIO,
    *,
    findings_destination: str | Path | None = None,
    replace: bool = False,
    inputs: Iterable[str | Path] = (),
) -> PublicationPlan:
    """Check artifact destinations before any input is read, or raise ArtifactGenerationError.

    Canonical JSON goes to a file path or to a binary stream; the Findings GeoPackage is
    optional. Without `replace` no file destination may exist, and no file destination may
    alias another destination or any of `inputs`.
    """

    return _publication.plan_publication(
        json_destination, findings_destination, replace=replace, inputs=inputs
    )


def publish_validation_result(plan: PublicationPlan, result: ValidationResult) -> CommitState:
    """Publish canonical JSON, then the Findings GeoPackage, from one serialisation.

    Each file is staged beside its destination, flushed to disk, verified, and committed
    atomically after its destination is checked again. A failure raises ArtifactGenerationError
    carrying the CommitState, so the caller knows which artifacts were committed.
    """

    return _publication.publish_validation_result(plan, result)


__all__ = [
    "ArtifactGenerationError",
    "CancellationToken",
    "CommitState",
    "ContractValidationError",
    "DatasetTarget",
    "ExecutionControl",
    "ExecutionProfile",
    "FeatureTarget",
    "FieldTarget",
    "Finding",
    "FindingTarget",
    "InvalidValidationRequestError",
    "LayerTarget",
    "Point",
    "PublicationPlan",
    "ResourceBudget",
    "ResultProvenance",
    "ResultSummary",
    "RuleOutcome",
    "RuleOutcomeStatus",
    "Severity",
    "SourceType",
    "TechnicalFailure",
    "TechnicalFailureCategory",
    "ValidationContract",
    "ValidationResult",
    "Verdict",
    "__version__",
    "load_validation_contract",
    "plan_publication",
    "publish_validation_result",
    "serialize_validation_result_json",
    "validate_delivery_package",
]
