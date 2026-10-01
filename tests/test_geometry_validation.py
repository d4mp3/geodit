from __future__ import annotations

import json
import sqlite3
import struct
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
import pyogrio.raw
import pytest
from click.testing import CliRunner
from shapely import from_wkt, to_wkb
from shapely.geometry import LineString, Point, Polygon

from geolint_cli.main import click_cli as cli
from geolint_core import (
    ExecutionControl,
    ResourceBudget,
    RuleOutcomeStatus,
    ValidationResult,
    Verdict,
    validate_delivery_package,
)
from geolint_core._ingestion import (
    _CrsStatus,
    _GeometryColumnSnapshot,
    _GeometryState,
    _LayerSnapshot,
)
from geolint_core._rule_types import REGISTRY
from geolint_core._rule_types._run import _RuleRun


def _contract_bytes() -> bytes:
    return b"""\
schema_version: 1
contract_id: phase01-reference
contract_version: 1.0.0
expected_crs: EPSG:2180
rules:
  - rule_id: geometry_valid
    type: geometry_valid
    severity: error
    suggested_action: Repair invalid geometry.
    config: {layer: features}
  - rule_id: geometry_not_empty
    type: geometry_not_empty
    severity: error
    suggested_action: Add geometry.
    config: {layer: features}
  - rule_id: features_required
    type: required_layers
    severity: error
    suggested_action: Add features.
    config: {layers: [features]}
"""


def _validate(package_bytes: bytes) -> ValidationResult:
    return validate_delivery_package(
        package_bytes,
        _contract_bytes(),
        resource_budget=ResourceBudget.phase01_local_v1(),
        execution_control=ExecutionControl(max_elapsed_seconds=5.0),
    )


def _mixed_geopackage_bytes(path: Path) -> bytes:
    geometries = np.asarray(
        [
            None,
            to_wkb(Point()),
            to_wkb(Polygon([(0, 0), (2, 2), (2, 0), (0, 2), (0, 0)])),
            to_wkb(Point(1, 2, 3)),
            to_wkb(Point(4, 5)),
            to_wkb(LineString([(0, 0), (1, 1)])),
        ],
        dtype=object,
    )
    pyogrio.raw.write(
        path,
        geometries,
        [np.arange(len(geometries), dtype=np.int64)],
        ["sequence"],
        layer="features",
        driver="GPKG",
        geometry_type="Unknown",
        crs="EPSG:2180",
        layer_options={"SPATIAL_INDEX": "NO"},
    )
    measured_point_wkb = to_wkb(from_wkt("POINT M (4 5 6)"), flavor="iso")
    geopackage_header = b"GP\x00\x01" + struct.pack("<i", 2180)
    with sqlite3.connect(path) as connection:
        connection.execute(
            'UPDATE "features" SET geom = ? WHERE fid = 5',
            (geopackage_header + measured_point_wkb,),
        )
    return path.read_bytes()


def test_geometry_rules_report_null_empty_and_invalid_without_excluding_valid_peers(
    tmp_path: Path,
) -> None:
    package_bytes = _mixed_geopackage_bytes(tmp_path / "mixed.gpkg")

    first = _validate(package_bytes)
    second = _validate(package_bytes)

    assert first == second
    assert first.verdict is Verdict.FAIL
    observed_findings = tuple(
        (finding.rule_id, finding.target["feature_ref"]) for finding in first.findings
    )
    assert observed_findings == (
        ("geometry_valid", {"index": 2}),
        ("geometry_not_empty", {"index": 0}),
        ("geometry_not_empty", {"index": 1}),
    )
    assert tuple(finding.details["reason"] for finding in first.findings) == (
        "invalid",
        "null",
        "empty",
    )
    assert tuple(finding.finding_id for finding in first.findings) == (
        "F000001",
        "F000002",
        "F000003",
    )
    assert all(finding.diagnostic_geometry is None for finding in first.findings)
    assert tuple(outcome.status for outcome in first.rule_outcomes) == (
        RuleOutcomeStatus.COMPLETED,
        RuleOutcomeStatus.COMPLETED,
        RuleOutcomeStatus.COMPLETED,
    )
    assert tuple(outcome.finding_count for outcome in first.rule_outcomes) == (1, 2, 0)


def test_missing_geometry_column_reports_layer_finding_and_withholds_validity(
    tmp_path: Path,
) -> None:
    package_path = tmp_path / "nonspatial.gpkg"
    pyogrio.raw.write(
        package_path,
        None,
        [np.asarray(["a", "b"], dtype=object)],
        ["name"],
        layer="features",
        driver="GPKG",
    )

    result = _validate(package_path.read_bytes())

    assert result.verdict is Verdict.FAIL
    assert len(result.findings) == 1
    assert result.findings[0].rule_id == "geometry_not_empty"
    assert result.findings[0].target == {"kind": "layer", "layer": "features"}
    assert result.findings[0].details == {"layer": "features", "reason": "missing_geometry_column"}
    assert result.findings[0].diagnostic_geometry is None
    assert result.rule_outcomes[0].status is RuleOutcomeStatus.NOT_EVALUATED
    assert result.rule_outcomes[0].root_blocking_finding_ids == ("F000001",)
    assert result.rule_outcomes[1].status is RuleOutcomeStatus.COMPLETED


def test_valid_z_and_m_geometries_pass_both_rules(tmp_path: Path) -> None:
    _mixed_geopackage_bytes(tmp_path / "mixed.gpkg")
    with sqlite3.connect(tmp_path / "mixed.gpkg") as connection:
        connection.execute('DELETE FROM "features" WHERE fid IN (1, 2, 3)')

    result = _validate((tmp_path / "mixed.gpkg").read_bytes())

    assert result.verdict is Verdict.PASS
    assert result.findings == ()
    assert all(outcome.status is RuleOutcomeStatus.COMPLETED for outcome in result.rule_outcomes)


def test_validity_emits_one_finding_for_each_invalid_eligible_feature(tmp_path: Path) -> None:
    package_path = tmp_path / "invalid-peers.gpkg"
    _mixed_geopackage_bytes(package_path)
    invalid_polygon = to_wkb(Polygon([(3, 0), (5, 2), (5, 0), (3, 2), (3, 0)]))
    geopackage_header = b"GP\x00\x01" + struct.pack("<i", 2180)
    with sqlite3.connect(package_path) as connection:
        connection.execute(
            'UPDATE "features" SET geom = ? WHERE fid = 6',
            (geopackage_header + invalid_polygon,),
        )

    result = _validate(package_path.read_bytes())

    assert tuple(
        finding.target["feature_ref"]
        for finding in result.findings
        if finding.rule_id == "geometry_valid"
    ) == ({"index": 2}, {"index": 5})
    assert result.rule_outcomes[0].finding_count == 2


def test_shapefile_zip_geometry_rules_report_source_observations(tmp_path: Path) -> None:
    shapefile_path = tmp_path / "features.shp"
    pyogrio.raw.write(
        shapefile_path,
        np.asarray(
            [
                None,
                to_wkb(Polygon([(0, 0), (2, 2), (2, 0), (0, 2), (0, 0)])),
                to_wkb(Polygon([(3, 0), (5, 0), (5, 2), (3, 2), (3, 0)])),
            ],
            dtype=object,
        ),
        [np.asarray([0, 1, 2], dtype=np.int64)],
        ["sequence"],
        driver="ESRI Shapefile",
        geometry_type="Polygon",
        crs="EPSG:2180",
    )
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        for member in sorted(tmp_path.iterdir()):
            archive.writestr(member.name, member.read_bytes())

    result = _validate(buffer.getvalue())

    assert result.provenance.details["delivery_package_format"] == "shapefile_zip"
    observed_findings = tuple(
        (finding.rule_id, finding.target["feature_ref"]) for finding in result.findings
    )
    assert observed_findings == (
        ("geometry_valid", {"index": 1}),
        ("geometry_not_empty", {"index": 0}),
    )


def test_cli_reports_geometry_findings_without_unsafe_locations(tmp_path: Path) -> None:
    delivery_path = tmp_path / "mixed.gpkg"
    contract_path = tmp_path / "contract.yml"
    _mixed_geopackage_bytes(delivery_path)
    contract_path.write_bytes(_contract_bytes())

    result = CliRunner().invoke(
        cli,
        ["validate", str(delivery_path), "--contract", str(contract_path)],
    )

    document = json.loads(result.stdout_bytes)
    assert result.exit_code == 1
    assert document["verdict"] == "fail"
    observed_findings = [
        (finding["rule_id"], finding["target"]["feature_ref"]) for finding in document["findings"]
    ]
    assert observed_findings == [
        ("geometry_valid", {"index": 2}),
        ("geometry_not_empty", {"index": 0}),
        ("geometry_not_empty", {"index": 1}),
    ]
    assert all(finding["diagnostic_geometry"] is None for finding in document["findings"])


def test_geometry_rules_refuse_geometry_states_that_do_not_cover_every_feature() -> None:
    state = _GeometryState("Point", 2180, False, False, True, False, False)
    layer = _LayerSnapshot(
        name="features",
        fields=(),
        feature_count=2,
        geometry=_GeometryColumnSnapshot(
            crs="EPSG:2180",
            crs_status=_CrsStatus.USABLE,
            declared_type="Point",
            values=np.asarray([b""], dtype=object),
            states=(state,),
        ),
    )
    rule_type = REGISTRY["geometry_not_empty"]
    run = cast(_RuleRun, SimpleNamespace(layers={"features": layer}))

    with pytest.raises(AssertionError, match="geometry states must cover every feature"):
        rule_type.evaluate(run, rule_type.configuration(layer="features"))
