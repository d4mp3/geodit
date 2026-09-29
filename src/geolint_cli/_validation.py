from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import click

from geolint_core import (
    CancellationToken,
    ExecutionControl,
    ResourceBudget,
    TechnicalFailure,
    ValidationResult,
    serialize_validation_result_json,
    validate_delivery_package,
)
from geolint_core._contracts import load_validation_contract
from geolint_core._rule_plan import compile_rule_plan


class ContractAccessFailure(Exception):
    """The local Validation Contract bytes could not be captured."""


class DeliveryPackageAccessFailure(Exception):
    """The local Delivery Package bytes could not be captured."""


def run_local_validation(
    delivery_package_path: Path,
    contract_path: Path,
    *,
    resource_budget: ResourceBudget,
    execution_control: ExecutionControl,
    cancellation_token: CancellationToken | None = None,
) -> tuple[ValidationResult, bytes]:
    try:
        contract_bytes = contract_path.read_bytes()
    except OSError as error:
        raise ContractAccessFailure("Validation Contract could not be read.") from error
    if not contract_bytes:
        raise ContractAccessFailure("Validation Contract is empty.")
    compile_rule_plan(load_validation_contract(contract_bytes))
    read_limit = min(resource_budget.max_source_bytes + 1, sys.maxsize)
    try:
        if delivery_package_path == Path("-"):
            delivery_package_bytes = click.get_binary_stream("stdin").read(read_limit)
        else:
            with delivery_package_path.open("rb") as stream:
                delivery_package_bytes = stream.read(read_limit)
    except OSError as error:
        raise DeliveryPackageAccessFailure("Delivery Package could not be read.") from error
    if not delivery_package_bytes:
        raise DeliveryPackageAccessFailure("Delivery Package is empty.")
    if len(delivery_package_bytes) > resource_budget.max_source_bytes:
        raise TechnicalFailure(
            "validation_work_limit_exceeded",
            "Delivery Package exceeds the configured source byte limit.",
        )
    result = validate_delivery_package(
        delivery_package_bytes,
        contract_bytes,
        resource_budget=resource_budget,
        execution_control=replace(execution_control, cancellation_token=cancellation_token),
    )
    return result, serialize_validation_result_json(result)
