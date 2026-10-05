"""Deterministic validation engine shared by GeoLint CLI and workers."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from geolint_core._errors import (
    ArtifactGenerationError,
    ContractValidationError,
    InvalidValidationRequestError,
)
from geolint_core._execution_profile import CancellationToken, ExecutionControl, ResourceBudget
from geolint_core._rule_outcome import RuleOutcomeStatus
from geolint_core._severity import Severity
from geolint_core._technical_failure import TechnicalFailure, TechnicalFailureDiagnostic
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
        return _check_contract(validation_contract_bytes, before_planning=lambda: None)
    except ContractValidationError:
        raise
    except Exception as error:
        raise _unexpected_failure(error) from error


def _check_contract(
    validation_contract_bytes: bytes, *, before_planning: Callable[[], None]
) -> ValidationContract:
    from geolint_core._contracts import load_validation_contract as load
    from geolint_core._rule_plan import compile_rule_plan

    contract = load(validation_contract_bytes)
    before_planning()
    return ValidationContract(contract, compile_rule_plan(contract))


def validate_delivery_package(
    delivery_package_bytes: bytes,
    validation_contract_bytes: bytes,
    *,
    resource_budget: ResourceBudget,
    execution_control: ExecutionControl,
) -> ValidationResult:
    """Validate immutable Delivery Package bytes against Validation Contract bytes."""

    _validate_request_bytes(
        delivery_package_bytes,
        field_name="delivery_package_bytes",
        code="invalid_delivery_package_bytes",
    )
    _validate_request_bytes(
        validation_contract_bytes,
        field_name="validation_contract_bytes",
        code="invalid_validation_contract_bytes",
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
        from geolint_core._provenance import build_result_provenance
        from geolint_core._result_assembly import assemble_validation_result
        from geolint_core._validation import evaluate_rule_plan

        guard = _ExecutionGuard(execution_control)
        guard.check()
        # A deadline or cancellation observed after parsing still wins over planning diagnostics.
        validation_contract = _check_contract(
            validation_contract_bytes, before_planning=guard.check
        )
        contract, plan = validation_contract._contract, validation_contract._plan
        guard.check()
        dataset = read_dataset_artifact(delivery_package_bytes, resource_budget, guard=guard)
        guard.check()

        evaluation = evaluate_rule_plan(
            plan, contract, dataset, resource_budget=resource_budget, guard=guard
        )
        provenance = build_result_provenance(
            contract, dataset, validation_contract_bytes=validation_contract_bytes
        )
        result = assemble_validation_result(plan, evaluation, provenance)
        guard.check()
        return result
    except ContractValidationError, TechnicalFailure:
        raise
    except Exception as error:
        raise _unexpected_failure(error) from error


def _unexpected_failure(error: Exception) -> TechnicalFailure:
    if isinstance(error, MemoryError):
        code = "engine_resource_exhausted"
        message = "Validation engine resources were exhausted."
    else:
        code = "engine_internal_error"
        message = "Validation engine could not complete."
    return TechnicalFailure(code, message, diagnostic=TechnicalFailureDiagnostic(code, message, {}))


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
