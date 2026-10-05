"""Validate through the public core, alone or alongside the CLI, or evaluate a Dataset."""

from __future__ import annotations

import json
from dataclasses import fields, replace
from pathlib import Path
from tempfile import TemporaryDirectory

from click.testing import CliRunner

from geolint_cli.main import click_cli
from geolint_core import (
    ContractValidationError,
    ExecutionControl,
    ResourceBudget,
    TechnicalFailure,
    ValidationContract,
    ValidationResult,
    Verdict,
    load_validation_contract,
    serialize_validation_result_json,
    validate_delivery_package,
)
from geolint_core._dataset import _Dataset
from geolint_core._execution import _ExecutionGuard
from geolint_core._validation import evaluate_dataset

# Generous enough for slow hosts; tests about the deadline pass their own ExecutionControl.
DEADLINE_SECONDS = 60.0


def validate(
    package: bytes,
    contract: bytes,
    *,
    resource_budget: ResourceBudget | None = None,
    execution_control: ExecutionControl | None = None,
) -> ValidationResult:
    """Load and validate through the public core with the baseline budget and a deadline."""

    resource_budget, execution_control = _baseline(resource_budget, execution_control)
    return validate_delivery_package(
        package,
        load_validation_contract(contract),
        resource_budget=resource_budget,
        execution_control=execution_control,
    )


def evaluate(
    dataset: _Dataset,
    contract: bytes,
    *,
    resource_budget: ResourceBudget | None = None,
    execution_control: ExecutionControl | None = None,
) -> ValidationResult:
    """Evaluate an in-memory Dataset like `validate`, through the internal evaluation entry."""

    return evaluate_contract(
        dataset,
        load_validation_contract(contract),
        resource_budget=resource_budget,
        execution_control=execution_control,
    )


def evaluate_contract(
    dataset: _Dataset,
    validation_contract: ValidationContract,
    *,
    resource_budget: ResourceBudget | None = None,
    execution_control: ExecutionControl | None = None,
) -> ValidationResult:
    """Evaluate an in-memory Dataset like `evaluate`, against an already loaded contract."""

    resource_budget, execution_control = _baseline(resource_budget, execution_control)
    return evaluate_dataset(
        validation_contract,
        dataset,
        resource_budget=resource_budget,
        guard=_ExecutionGuard(execution_control),
    )


def validate_through_core_and_cli(
    package: bytes,
    contract: bytes,
    *,
    resource_budget: ResourceBudget | None = None,
    execution_control: ExecutionControl | None = None,
) -> ValidationResult:
    """Validate like `validate` and prove that contract loading and the CLI agree."""

    resource_budget, execution_control = _baseline(resource_budget, execution_control)
    result: ValidationResult | None = None
    failure: ContractValidationError | TechnicalFailure | None = None
    try:
        result = validate(
            package,
            contract,
            resource_budget=resource_budget,
            execution_control=execution_control,
        )
    except (ContractValidationError, TechnicalFailure) as error:
        failure = error

    with TemporaryDirectory(prefix="geolint-conformance-") as directory:
        contract_path = Path(directory) / "contract.yml"
        contract_path.write_bytes(contract)
        # CLI profiles require per-item ceilings no greater than their totals.
        # Clamping redundant ceilings preserves the set of admitted workloads.
        cli_budget = replace(
            resource_budget,
            max_features_per_layer=min(
                resource_budget.max_features_per_layer, resource_budget.max_total_features
            ),
            max_coordinates_per_feature=min(
                resource_budget.max_coordinates_per_feature, resource_budget.max_total_coordinates
            ),
            max_variable_width_value_bytes=min(
                resource_budget.max_variable_width_value_bytes,
                resource_budget.max_total_variable_width_bytes,
            ),
            max_spatial_candidate_pairs_per_rule=min(
                resource_budget.max_spatial_candidate_pairs_per_rule,
                resource_budget.max_total_spatial_candidate_pairs,
            ),
        )
        values = {field.name: getattr(cli_budget, field.name) for field in fields(cli_budget)}
        values["max_archive_uncompressed_bytes"] = values.pop("max_expanded_archive_bytes")
        limits = [item for name, value in values.items() for item in ("--limit", f"{name}={value}")]
        cli = CliRunner().invoke(
            click_cli,
            [
                "validate",
                "-",
                "--contract",
                str(contract_path),
                "--error-format",
                "json",
                "--max-elapsed-seconds",
                str(execution_control.max_elapsed_seconds),
                *limits,
            ],
            input=package,
        )

    try:
        rule_types = load_validation_contract(contract).rule_types
    except ContractValidationError as error:
        assert isinstance(failure, ContractValidationError)
        assert (error.code, error.message, error.details) == (
            failure.code,
            failure.message,
            failure.details,
        )
    else:
        assert not isinstance(failure, ContractValidationError)
        if result is not None:
            assert tuple(rule_types) == tuple(outcome.rule_id for outcome in result.rule_outcomes)

    if failure is not None:
        if isinstance(failure, ContractValidationError):
            exit_code, kind = 3, "contract_validation_failure"
        elif failure.code == "unsupported_package_format":
            exit_code, kind = 4, "technical_failure"
        else:
            exit_code, kind = 2, "technical_failure"
        assert cli.exit_code == exit_code, cli.stderr
        assert cli.stdout_bytes == b""
        diagnostic = json.loads(cli.stderr_bytes)
        assert (diagnostic["kind"], diagnostic["code"]) == (kind, failure.code)
        raise failure

    assert result is not None
    assert cli.exit_code == (0 if result.verdict is Verdict.PASS else 1), cli.stderr
    assert cli.stderr_bytes == b""
    assert cli.stdout_bytes == serialize_validation_result_json(result)
    return result


def _baseline(
    resource_budget: ResourceBudget | None, execution_control: ExecutionControl | None
) -> tuple[ResourceBudget, ExecutionControl]:
    return (
        ResourceBudget.phase01_local_v1() if resource_budget is None else resource_budget,
        ExecutionControl(DEADLINE_SECONDS) if execution_control is None else execution_control,
    )
