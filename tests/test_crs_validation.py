from __future__ import annotations

import json
import re
from pathlib import Path

from click.testing import CliRunner
from shapely.geometry import Point

from geolint_cli.main import click_cli as cli
from geolint_core import RuleOutcomeStatus, Severity, Verdict
from support.contracts import contract, rule
from support.dataset_artifacts import (
    Layer,
    geopackage,
    shapefile_members,
    shapefile_zip,
    zip_archive,
)
from support.validation import validate


def _roads(*, crs: str | None = "EPSG:2180") -> Layer:
    return Layer("roads", {"road_id": ["R-1"]}, [Point(1, 2)], geometry_type="Point", crs=crs)


def _contract_bytes(*, expected_crs: str = "EPSG:2180") -> bytes:
    return contract(
        rule(
            "roads_crs_matches",
            "crs_matches",
            "{layer: roads}",
            suggested_action="Reproject roads to the expected CRS.",
        ),
        rule(
            "roads_crs_present",
            "crs_present",
            "{layer: roads}",
            suggested_action="Assign a usable CRS to roads.",
        ),
        rule(
            "roads_required", "required_layers", "{layers: [roads]}", suggested_action="Add roads."
        ),
        expected_crs=expected_crs,
    )


def test_missing_crs_produces_one_root_finding_and_withholds_the_usable_crs_fact(
    tmp_path: Path,
) -> None:
    result = validate(
        shapefile_zip(tmp_path / "shapefile", _roads(crs=None)),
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
    result = validate(
        zip_archive(
            {
                **shapefile_members(tmp_path / "shapefile", _roads(crs=None)),
                "roads.prj": b"not a coordinate reference system",
            }
        ),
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
    result = validate(
        geopackage(tmp_path / "roads.gpkg", _roads(crs="EPSG:4326")),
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
    result = validate(
        geopackage(tmp_path / "roads.gpkg", _roads(crs="OGC:CRS84")),
        _contract_bytes(expected_crs="EPSG:4326"),
    )

    assert result.verdict is Verdict.PASS
    assert result.findings == ()
    assert all(outcome.status is RuleOutcomeStatus.COMPLETED for outcome in result.rule_outcomes)


def test_authorityless_mismatch_uses_a_bounded_deterministic_crs_identifier(
    tmp_path: Path,
) -> None:
    custom_crs = "+proj=aeqd +lat_0=10.123 +lon_0=20.456 +datum=WGS84 +units=m +no_defs +type=crs"
    package_bytes = geopackage(tmp_path / "custom.gpkg", _roads(crs=custom_crs))

    first = validate(package_bytes, _contract_bytes())
    second = validate(package_bytes, _contract_bytes())

    assert first == second
    actual_crs = first.findings[0].details["actual_crs"]
    assert isinstance(actual_crs, str)
    assert re.fullmatch(r"custom:sha256:[0-9a-f]{64}", actual_crs)
    assert custom_crs not in first.findings[0].message


def test_cli_bounds_authorityless_crs_diagnostics(tmp_path: Path) -> None:
    custom_crs = "+proj=aeqd +lat_0=10.123 +lon_0=20.456 +datum=WGS84 +units=m +no_defs +type=crs"
    delivery_path = tmp_path / "custom.gpkg"
    contract_path = tmp_path / "custom.yml"
    geopackage(delivery_path, _roads(crs=custom_crs))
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
            shapefile_zip(tmp_path / "missing", _roads(crs=None)),
            "EPSG:2180",
            1,
            {"layer": "roads", "reason": "missing"},
        ),
        (
            "unusable",
            zip_archive(
                {
                    **shapefile_members(tmp_path / "unusable", _roads(crs=None)),
                    "roads.prj": b"not a coordinate reference system",
                }
            ),
            "EPSG:2180",
            1,
            {"layer": "roads", "reason": "unusable"},
        ),
        (
            "mismatched",
            geopackage(tmp_path / "mismatched.gpkg", _roads(crs="EPSG:4326")),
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
            geopackage(tmp_path / "equivalent.gpkg", _roads(crs="OGC:CRS84")),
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
