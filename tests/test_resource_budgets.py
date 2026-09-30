from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from typing import cast
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
import pyogrio.raw
import pytest
from click.testing import CliRunner
from shapely import to_wkb
from shapely.geometry import LineString

from conformance_surfaces import validate_through_core_and_cli
from geolint_cli.main import click_cli as cli
from geolint_core import (
    ExecutionControl,
    ResourceBudget,
    TechnicalFailure,
    ValidationResult,
    Verdict,
)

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
    return f"""\
schema_version: 1
contract_id: resource-budget-boundaries
contract_version: 1.0.0
expected_crs: EPSG:2180
rules:
  - rule_id: required_layers
    type: required_layers
    severity: error
    suggested_action: Add the missing layer.
    config:
      layers: [{layers}]
""".encode()


def _write_layer(path: Path, *, driver: str, layer: str | None, append: bool) -> None:
    geometries = np.asarray(
        [
            to_wkb(LineString([(0, 0), (1, 1), (2, 2)])),
            to_wkb(LineString([(3, 3), (4, 4), (5, 5)])),
        ],
        dtype=object,
    )
    pyogrio.raw.write(
        path,
        geometries,
        [
            np.asarray(["é", "é"], dtype=object),
            np.asarray([1, 2], dtype=np.int64),
        ],
        ["name", "sequence"],
        layer=layer,
        driver=driver,
        geometry_type="LineString",
        crs="EPSG:2180",
        append=append,
    )


def _geopackage_bytes(tmp_path: Path) -> bytes:
    path = tmp_path / "resource-limits.gpkg"
    _write_layer(path, driver="GPKG", layer="first", append=False)
    _write_layer(path, driver="GPKG", layer="second", append=True)
    return path.read_bytes()


def _shapefile_zip_bytes(tmp_path: Path) -> bytes:
    source_directory = tmp_path / "resource-limit-shapefiles"
    source_directory.mkdir()
    for layer_name in ("first", "second"):
        _write_layer(
            source_directory / f"{layer_name}.shp",
            driver="ESRI Shapefile",
            layer=None,
            append=False,
        )
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        for path in sorted(source_directory.iterdir()):
            if path.suffix.lower() in {".shp", ".shx", ".dbf", ".prj", ".cpg"}:
                archive.writestr(path.name, path.read_bytes())
    return buffer.getvalue()


@pytest.fixture(params=[_geopackage_bytes, _shapefile_zip_bytes], ids=["geopackage", "zip"])
def generated_package_bytes(
    request: pytest.FixtureRequest,
    tmp_path: Path,
) -> bytes:
    factory = cast(Callable[[Path], bytes], request.param)
    return factory(tmp_path)


def _validate(
    package_bytes: bytes,
    budget: ResourceBudget,
    contract_bytes: bytes | None = None,
) -> ValidationResult:
    return validate_through_core_and_cli(
        package_bytes,
        contract_bytes or _contract_bytes(),
        resource_budget=budget,
        execution_control=ExecutionControl(max_elapsed_seconds=5.0),
    )


def test_generated_delivery_package_workloads_are_accepted_at_every_exact_limit(
    generated_package_bytes: bytes,
) -> None:
    budget = replace(ResourceBudget.phase01_local_v1(), **_WORKLOAD_LIMITS)

    result = _validate(generated_package_bytes, budget)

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
        _validate(generated_package_bytes, budget)

    assert error.value.code == "validation_work_limit_exceeded"


def test_source_bytes_are_accepted_at_equality_and_rejected_above_it(
    generated_package_bytes: bytes,
) -> None:
    exact_budget = replace(
        ResourceBudget.phase01_local_v1(),
        max_source_bytes=len(generated_package_bytes),
    )

    assert _validate(generated_package_bytes, exact_budget).verdict is Verdict.PASS

    with pytest.raises(TechnicalFailure) as error:
        _validate(
            generated_package_bytes,
            replace(exact_budget, max_source_bytes=len(generated_package_bytes) - 1),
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

    assert _validate(generated_package_bytes, exact) == _validate(generated_package_bytes, larger)


def test_findings_are_accepted_at_equality_and_never_truncated(
    generated_package_bytes: bytes,
) -> None:
    contract_bytes = _contract_bytes("missing_a", "missing_b")
    exact_budget = replace(ResourceBudget.phase01_local_v1(), max_findings=2)

    result = _validate(generated_package_bytes, exact_budget, contract_bytes)

    assert result.verdict is Verdict.FAIL
    assert tuple(finding.finding_id for finding in result.findings) == ("F000001", "F000002")

    with pytest.raises(TechnicalFailure) as error:
        _validate(
            generated_package_bytes,
            replace(exact_budget, max_findings=1),
            contract_bytes,
        )

    assert error.value.code == "validation_work_limit_exceeded"


def test_cli_reports_a_default_profile_work_limit_without_partial_output(tmp_path: Path) -> None:
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        for index in range(257):
            archive.writestr(f"entry-{index}/", b"")
    delivery_path = tmp_path / "too-many-entries.zip"
    contract_path = tmp_path / "contract.yml"
    delivery_path.write_bytes(buffer.getvalue())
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
