from __future__ import annotations

import json
import re
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
import pyogrio.raw
from click.testing import CliRunner
from shapely import to_wkb
from shapely.geometry import Point

from geolint_cli.main import click_cli as cli
from geolint_core import (
    ExecutionControl,
    ResourceBudget,
    RuleOutcomeStatus,
    Severity,
    ValidationResult,
    Verdict,
    validate_delivery_package,
)


def _shapefile_zip_bytes(tmp_path: Path, *, prj: bytes | None) -> bytes:
    source_directory = tmp_path / "shapefile"
    source_directory.mkdir(parents=True)
    shapefile_path = source_directory / "roads.shp"
    pyogrio.raw.write(
        shapefile_path,
        np.asarray([to_wkb(Point(1, 2))], dtype=object),
        [np.asarray(["R-1"], dtype=object)],
        ["road_id"],
        driver="ESRI Shapefile",
        geometry_type="Point",
        crs="EPSG:2180",
    )
    prj_path = shapefile_path.with_suffix(".prj")
    if prj is None:
        prj_path.unlink()
    else:
        prj_path.write_bytes(prj)

    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        for path in source_directory.iterdir():
            archive.writestr(path.name, path.read_bytes())
    return buffer.getvalue()


def _geopackage_bytes(path: Path, *, crs: str) -> bytes:
    pyogrio.raw.write(
        path,
        np.asarray([to_wkb(Point(1, 2))], dtype=object),
        [np.asarray(["R-1"], dtype=object)],
        ["road_id"],
        layer="roads",
        driver="GPKG",
        geometry_type="Point",
        crs=crs,
    )
    return path.read_bytes()


def _contract_bytes(*, expected_crs: str = "EPSG:2180") -> bytes:
    return f"""\
schema_version: 1
contract_id: phase01-reference
contract_version: 1.0.0
expected_crs: {expected_crs}
rules:
  - rule_id: roads_crs_matches
    type: crs_matches
    severity: error
    suggested_action: Reproject roads to the expected CRS.
    config: {{layer: roads}}
  - rule_id: roads_crs_present
    type: crs_present
    severity: error
    suggested_action: Assign a usable CRS to roads.
    config: {{layer: roads}}
  - rule_id: roads_required
    type: required_layers
    severity: error
    suggested_action: Add roads.
    config: {{layers: [roads]}}
""".encode()


def _validate(package_bytes: bytes, contract_bytes: bytes) -> ValidationResult:
    return validate_delivery_package(
        package_bytes,
        contract_bytes,
        resource_budget=ResourceBudget.phase01_local_v1(),
        execution_control=ExecutionControl(max_elapsed_seconds=5.0),
    )


def test_missing_crs_produces_one_root_finding_and_withholds_the_usable_crs_fact(
    tmp_path: Path,
) -> None:
    result = _validate(
        _shapefile_zip_bytes(tmp_path, prj=None),
        _contract_bytes(),
    )

    assert result.verdict is Verdict.FAIL
    assert tuple(outcome.status for outcome in result.rule_outcomes) == (
        RuleOutcomeStatus.NOT_EVALUATED,
        RuleOutcomeStatus.COMPLETED,
        RuleOutcomeStatus.COMPLETED,
    )
    assert result.rule_outcomes[0].root_blocking_finding_ids == ("F000001",)
    assert result.findings[0].rule_id == "roads_crs_present"
    assert result.findings[0].message == "Layer 'roads' has no coordinate reference system."
    assert result.findings[0].target == {"kind": "layer", "layer": "roads"}
    assert result.findings[0].details == {"layer": "roads", "reason": "missing"}


def test_unusable_crs_is_a_rule_finding_instead_of_a_technical_failure(
    tmp_path: Path,
) -> None:
    result = _validate(
        _shapefile_zip_bytes(tmp_path, prj=b"not a coordinate reference system"),
        _contract_bytes(),
    )

    assert result.verdict is Verdict.FAIL
    assert result.rule_outcomes[0].status is RuleOutcomeStatus.NOT_EVALUATED
    assert result.rule_outcomes[0].root_blocking_finding_ids == ("F000001",)
    assert result.findings[0].rule_id == "roads_crs_present"
    assert result.findings[0].message == (
        "Layer 'roads' has an unusable coordinate reference system."
    )
    assert result.findings[0].details == {"layer": "roads", "reason": "unusable"}


def test_genuine_crs_mismatch_produces_the_configured_finding_without_reprojection(
    tmp_path: Path,
) -> None:
    result = _validate(
        _geopackage_bytes(tmp_path / "roads.gpkg", crs="EPSG:4326"),
        _contract_bytes(),
    )

    assert result.verdict is Verdict.FAIL
    assert tuple(outcome.status for outcome in result.rule_outcomes) == (
        RuleOutcomeStatus.COMPLETED,
        RuleOutcomeStatus.COMPLETED,
        RuleOutcomeStatus.COMPLETED,
    )
    assert result.findings[0].rule_id == "roads_crs_matches"
    assert result.findings[0].severity is Severity.ERROR
    assert result.findings[0].suggested_action == ("Reproject roads to the expected CRS.")
    assert result.findings[0].message == (
        "Layer 'roads' uses coordinate reference system 'EPSG:4326', not expected 'EPSG:2180'."
    )
    assert result.findings[0].target == {"kind": "layer", "layer": "roads"}
    assert result.findings[0].details == {
        "layer": "roads",
        "actual_crs": "EPSG:4326",
        "expected_crs": "EPSG:2180",
    }
    assert result.findings[0].diagnostic_geometry is None


def test_axis_order_only_difference_is_semantically_equivalent_under_xy_policy(
    tmp_path: Path,
) -> None:
    result = _validate(
        _geopackage_bytes(tmp_path / "roads.gpkg", crs="OGC:CRS84"),
        _contract_bytes(expected_crs="EPSG:4326"),
    )

    assert result.verdict is Verdict.PASS
    assert result.findings == ()
    assert all(outcome.status is RuleOutcomeStatus.COMPLETED for outcome in result.rule_outcomes)


def test_authorityless_mismatch_uses_a_bounded_deterministic_crs_identifier(
    tmp_path: Path,
) -> None:
    custom_crs = "+proj=aeqd +lat_0=10.123 +lon_0=20.456 +datum=WGS84 +units=m +no_defs +type=crs"
    package_bytes = _geopackage_bytes(tmp_path / "custom.gpkg", crs=custom_crs)

    first = _validate(package_bytes, _contract_bytes())
    second = _validate(package_bytes, _contract_bytes())

    assert first == second
    actual_crs = first.findings[0].details["actual_crs"]
    assert isinstance(actual_crs, str)
    assert re.fullmatch(r"custom:sha256:[0-9a-f]{64}", actual_crs)
    assert custom_crs not in first.findings[0].message


def test_cli_bounds_authorityless_crs_diagnostics(tmp_path: Path) -> None:
    custom_crs = "+proj=aeqd +lat_0=10.123 +lon_0=20.456 +datum=WGS84 +units=m +no_defs +type=crs"
    delivery_path = tmp_path / "custom.gpkg"
    contract_path = tmp_path / "custom.yml"
    _geopackage_bytes(delivery_path, crs=custom_crs)
    contract_path.write_bytes(_contract_bytes())

    result = CliRunner().invoke(
        cli,
        ["validate", str(delivery_path), "--contract", str(contract_path)],
    )

    document = json.loads(result.stdout_bytes)
    actual_crs = document["findings"][0]["details"]["actual_crs"]
    assert result.exit_code == 1
    assert re.fullmatch(r"custom:sha256:[0-9a-f]{64}", actual_crs)
    assert custom_crs.encode() not in result.stdout_bytes


def test_cli_covers_missing_unusable_mismatched_and_equivalent_crs(tmp_path: Path) -> None:
    cases = (
        (
            "missing",
            _shapefile_zip_bytes(tmp_path / "missing", prj=None),
            "EPSG:2180",
            1,
            {"layer": "roads", "reason": "missing"},
        ),
        (
            "unusable",
            _shapefile_zip_bytes(
                tmp_path / "unusable",
                prj=b"not a coordinate reference system",
            ),
            "EPSG:2180",
            1,
            {"layer": "roads", "reason": "unusable"},
        ),
        (
            "mismatched",
            _geopackage_bytes(tmp_path / "mismatched.gpkg", crs="EPSG:4326"),
            "EPSG:2180",
            1,
            {
                "layer": "roads",
                "actual_crs": "EPSG:4326",
                "expected_crs": "EPSG:2180",
            },
        ),
        (
            "equivalent",
            _geopackage_bytes(tmp_path / "equivalent.gpkg", crs="OGC:CRS84"),
            "EPSG:4326",
            0,
            None,
        ),
    )

    for name, package_bytes, expected_crs, exit_code, expected_details in cases:
        delivery_path = tmp_path / f"{name}.bin"
        contract_path = tmp_path / f"{name}.yml"
        delivery_path.write_bytes(package_bytes)
        contract_path.write_bytes(_contract_bytes(expected_crs=expected_crs))

        result = CliRunner().invoke(
            cli,
            ["validate", str(delivery_path), "--contract", str(contract_path)],
        )

        document = json.loads(result.stdout_bytes)
        assert result.exit_code == exit_code
        assert result.stderr_bytes == b""
        if expected_details is None:
            assert document["verdict"] == "pass"
            assert document["findings"] == []
        else:
            assert document["verdict"] == "fail"
            assert document["findings"][0]["details"] == expected_details
