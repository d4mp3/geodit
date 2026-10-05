from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from click.testing import CliRunner
from shapely.geometry import LineString

from geolint_cli.main import click_cli as cli
from geolint_core import ResourceBudget, TechnicalFailure, Verdict
from support.contracts import contract, rule
from support.dataset_artifacts import Layer, geopackage, shapefile_zip, zip_archive
from support.validation import validate_through_core_and_cli

_WORKLOAD_LIMITS = {
    "max_layers": 2,
    "max_fields_per_layer": 2,
    "max_features_per_layer": 2,
    "max_total_features": 4,
    "max_coordinates_per_feature": 3,
    "max_total_coordinates": 12,
    "max_variable_width_value_bytes": 2,
    "max_total_variable_width_bytes": 8,
}


def _contract_bytes(*required_layers: str) -> bytes:
    layers = ", ".join(required_layers or ("first", "second"))
    return contract(
        rule(
            "required_layers",
            "required_layers",
            f"{{layers: [{layers}]}}",
            suggested_action="Add the missing layer.",
        ),
        contract_id="resource-budget-boundaries",
    )


def _layer(name: str) -> Layer:
    return Layer(
        name,
        {"name": ["é", "é"], "sequence": [1, 2]},
        [LineString([(0, 0), (1, 1), (2, 2)]), LineString([(3, 3), (4, 4), (5, 5)])],
        geometry_type="LineString",
    )


@pytest.fixture(params=["geopackage", "zip"])
def generated_package_bytes(request: pytest.FixtureRequest, tmp_path: Path) -> bytes:
    layers = (_layer("first"), _layer("second"))
    if request.param == "geopackage":
        return geopackage(tmp_path / "resource-limits.gpkg", *layers)
    return shapefile_zip(tmp_path / "resource-limit-shapefiles", *layers)


def test_generated_delivery_package_workloads_are_accepted_at_every_exact_limit(
    generated_package_bytes: bytes,
) -> None:
    budget = replace(ResourceBudget.phase01_local_v1(), **_WORKLOAD_LIMITS)

    result = validate_through_core_and_cli(
        generated_package_bytes, _contract_bytes(), resource_budget=budget
    )

    assert result.verdict is Verdict.PASS


@pytest.mark.parametrize("limited_field", tuple(_WORKLOAD_LIMITS))
def test_generated_delivery_package_workloads_fail_immediately_above_each_limit(
    generated_package_bytes: bytes,
    limited_field: str,
) -> None:
    budget = replace(
        ResourceBudget.phase01_local_v1(),
        **{limited_field: _WORKLOAD_LIMITS[limited_field] - 1},
    )

    with pytest.raises(TechnicalFailure) as error:
        validate_through_core_and_cli(
            generated_package_bytes, _contract_bytes(), resource_budget=budget
        )

    assert error.value.code == "validation_work_limit_exceeded"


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

    assert error.value.code == "validation_work_limit_exceeded"


def test_sufficient_budget_changes_do_not_change_a_completed_validation_result(
    generated_package_bytes: bytes,
) -> None:
    exact = replace(ResourceBudget.phase01_local_v1(), **_WORKLOAD_LIMITS)
    larger = replace(
        ResourceBudget.phase01_local_v1(),
        **{name: value + 1 for name, value in _WORKLOAD_LIMITS.items()},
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

    assert error.value.code == "validation_work_limit_exceeded"


def test_cli_reports_a_default_profile_work_limit_without_partial_output(tmp_path: Path) -> None:
    delivery_path = tmp_path / "too-many-entries.zip"
    contract_path = tmp_path / "contract.yml"
    delivery_path.write_bytes(zip_archive({f"entry-{index}/": b"" for index in range(257)}))
    contract_path.write_bytes(_contract_bytes())

    result = CliRunner().invoke(
        cli,
        ["validate", str(delivery_path), "--contract", str(contract_path)],
    )

    assert result.exit_code == 2
    assert result.stdout_bytes == b""
    assert result.stderr_bytes == (
        b"Delivery Package exceeds the configured archive entry limit.\n"
    )
