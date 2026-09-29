from __future__ import annotations

from pathlib import Path

from geolint_core import (
    CancellationToken,
    ExecutionControl,
    ResourceBudget,
    ValidationResult,
    serialize_validation_result_json,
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
    return result, serialize_validation_result_json(result)
