from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from click.testing import CliRunner

from geolint_cli.main import click_cli as cli
from geolint_core import ResourceBudget, TechnicalFailure, Verdict
from support.contracts import contract, rule
from support.dataset_artifacts import geopackage, shapefile_zip, zip_archive
from support.validation import validate_through_core_and_cli
from support.workloads import WORKLOAD_AT_LIMITS, WORKLOAD_LAYERS, limit_facts, over_limit


def _contract_bytes(*required_layers: str) -> bytes:
    layers = ", ".join(required_layers or (layer.name for layer in WORKLOAD_LAYERS))
    return contract(
        rule(
            "required_layers",
            "required_layers",
            f"{{layers: [{layers}]}}",
            suggested_action="Add the missing layer.",
        ),
        contract_id="resource-budget-boundaries",
    )


@pytest.fixture(params=["geopackage", "zip"])
def generated_package_bytes(request: pytest.FixtureRequest, tmp_path: Path) -> bytes:
    if request.param == "geopackage":
        return geopackage(tmp_path / "resource-limits.gpkg", *WORKLOAD_LAYERS)
    return shapefile_zip(tmp_path / "resource-limit-shapefiles", *WORKLOAD_LAYERS)


def test_generated_dataset_artifact_workloads_are_accepted_at_every_exact_limit(
    generated_package_bytes: bytes,
) -> None:
    budget = replace(ResourceBudget.phase01_local_v1(), **WORKLOAD_AT_LIMITS)

    result = validate_through_core_and_cli(
        generated_package_bytes, _contract_bytes(), resource_budget=budget
    )

    assert result.verdict is Verdict.PASS


@pytest.mark.parametrize("limited_field", tuple(WORKLOAD_AT_LIMITS))
def test_generated_dataset_artifact_workloads_fail_immediately_above_each_limit(
    generated_package_bytes: bytes,
    limited_field: str,
) -> None:
    at_limits = replace(ResourceBudget.phase01_local_v1(), **WORKLOAD_AT_LIMITS)
    lowered = WORKLOAD_AT_LIMITS[limited_field] - 1
    budget = replace(at_limits, **{limited_field: lowered})

    with pytest.raises(TechnicalFailure) as error:
        validate_through_core_and_cli(
            generated_package_bytes, _contract_bytes(), resource_budget=budget
        )

    assert limit_facts(error.value) == over_limit(limited_field, lowered)


def test_source_bytes_are_accepted_at_equality_and_rejected_above_it(
    generated_package_bytes: bytes,
) -> None:
    exact_budget = replace(
        ResourceBudget.phase01_local_v1(),
        max_source_bytes=len(generated_package_bytes),
    )

    assert (
        validate_through_core_and_cli(
            generated_package_bytes, _contract_bytes(), resource_budget=exact_budget
        ).verdict
        is Verdict.PASS
    )

    with pytest.raises(TechnicalFailure) as error:
        validate_through_core_and_cli(
            generated_package_bytes,
            _contract_bytes(),
            resource_budget=replace(
                exact_budget, max_source_bytes=len(generated_package_bytes) - 1
            ),
        )

    assert limit_facts(error.value) == over_limit(
        "max_source_bytes", len(generated_package_bytes) - 1
    )


def test_sufficient_budget_changes_do_not_change_a_completed_validation_result(
    generated_package_bytes: bytes,
) -> None:
    exact = replace(ResourceBudget.phase01_local_v1(), **WORKLOAD_AT_LIMITS)
    larger = replace(
        ResourceBudget.phase01_local_v1(),
        **{name: value + 1 for name, value in WORKLOAD_AT_LIMITS.items()},
    )

    assert validate_through_core_and_cli(
        generated_package_bytes, _contract_bytes(), resource_budget=exact
    ) == validate_through_core_and_cli(
        generated_package_bytes, _contract_bytes(), resource_budget=larger
    )


def test_findings_are_accepted_at_equality_and_never_truncated(
    generated_package_bytes: bytes,
) -> None:
    contract_bytes = _contract_bytes("missing_a", "missing_b")
    exact_budget = replace(ResourceBudget.phase01_local_v1(), max_findings=2)

    result = validate_through_core_and_cli(
        generated_package_bytes, contract_bytes, resource_budget=exact_budget
    )

    assert result.verdict is Verdict.FAIL
    assert tuple(finding.finding_id for finding in result.findings) == ("F000001", "F000002")

    with pytest.raises(TechnicalFailure) as error:
        validate_through_core_and_cli(
            generated_package_bytes,
            contract_bytes,
            resource_budget=replace(exact_budget, max_findings=1),
        )

    assert limit_facts(error.value) == over_limit("max_findings", 1)


def test_cli_reports_a_default_profile_work_limit_without_partial_output(tmp_path: Path) -> None:
    dataset_artifact_path = tmp_path / "too-many-entries.zip"
    contract_path = tmp_path / "contract.yml"
    dataset_artifact_path.write_bytes(zip_archive({f"entry-{index}/": b"" for index in range(257)}))
    contract_path.write_bytes(_contract_bytes())

    result = CliRunner().invoke(
        cli,
        ["validate", str(dataset_artifact_path), "--contract", str(contract_path)],
    )

    assert result.exit_code == 2
    assert result.stdout_bytes == b""
    assert result.stderr_bytes == (
        b"Validation exceeds a configured resource limit. "
        b"[limit=max_archive_entries, configured_value=256]\n"
    )
