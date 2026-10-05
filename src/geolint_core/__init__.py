"""Deterministic validation engine shared by GeoLint CLI and workers."""

from __future__ import annotations

from pathlib import Path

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
from geolint_core._rule_outcome import RuleOutcomeStatus
from geolint_core._severity import Severity
from geolint_core._technical_failure import (
    TechnicalFailure,
    TechnicalFailureDiagnostic,
    unexpected_failure,
)
from geolint_core._validation_contract import ValidationContract
from geolint_core._validation_result import (
    Finding,
    ResultProvenance,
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
        from geolint_core._dataset_artifact import read_dataset_artifact
        from geolint_core._execution import _ExecutionGuard
        from geolint_core._validation import evaluate_dataset

        guard = _ExecutionGuard(execution_control)
        guard.check()
        dataset = read_dataset_artifact(delivery_package_bytes, resource_budget, guard=guard)
        guard.check()
        return evaluate_dataset(
            validation_contract, dataset, resource_budget=resource_budget, guard=guard
        )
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

    from geolint_core._canonical_json import serialize_validation_result_json as serialize

    return serialize(result)


def write_findings_geopackage(
    result: ValidationResult, destination: str | Path, *, replace: bool = False
) -> None:
    """Atomically publish a GeoPackage projection of a completed Validation Result."""

    from geolint_core._findings_geopackage import write_findings_geopackage as write

    if not isinstance(destination, str | Path):
        raise ArtifactGenerationError(
            "invalid_artifact_request",
            "The GeoPackage destination is invalid.",
            artifact_kind="findings_geopackage",
        )
    write(result, Path(destination), replace=replace)


__all__ = [
    "ArtifactGenerationError",
    "CancellationToken",
    "ContractValidationError",
    "ExecutionControl",
    "ExecutionProfile",
    "Finding",
    "InvalidValidationRequestError",
    "ResourceBudget",
    "ResultProvenance",
    "RuleOutcome",
    "RuleOutcomeStatus",
    "Severity",
    "TechnicalFailure",
    "TechnicalFailureDiagnostic",
    "ValidationContract",
    "ValidationResult",
    "Verdict",
    "__version__",
    "load_validation_contract",
    "serialize_validation_result_json",
    "validate_delivery_package",
    "write_findings_geopackage",
]
