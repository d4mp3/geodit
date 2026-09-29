from __future__ import annotations

import json
from collections.abc import Mapping
from hashlib import sha256
from pathlib import Path
from typing import cast

import numpy as np
import pyogrio
import pyogrio.raw
import pytest
from click.testing import CliRunner
from pyproj import CRS
from shapely import to_wkb
from shapely.geometry import Point

from geolint_cli.main import click_cli as cli
from geolint_core import (
    ArtifactGenerationError,
    ExecutionControl,
    ResourceBudget,
    ValidationResult,
    Verdict,
    serialize_validation_result_json,
    validate_delivery_package,
    write_findings_geopackage,
)
from gpkg_inspector import inspect_findings

CORPUS = Path(__file__).parent / "corpus" / "json_v1"


def _result(case: str) -> ValidationResult:
    return validate_delivery_package(
        (CORPUS / "point.gpkg").read_bytes(),
        (CORPUS / f"{case}.yml").read_bytes(),
        resource_budget=ResourceBudget.phase01_local_v1(),
        execution_control=ExecutionControl(10),
    )


@pytest.mark.parametrize("case", ["pass", "nonblocking", "fail", "not_evaluated"])
def test_corpus_findings_projection_is_logically_complete(tmp_path: Path, case: str) -> None:
    result = _result(case)
    destination = tmp_path / "findings.gpkg"

    write_findings_geopackage(result, destination)

    actual = inspect_findings(destination)
    manifest = json.loads((Path(__file__).parent / "corpus" / "gpkg_v1.json").read_text())
    case_manifest = manifest["cases"][case]
    assert manifest["artifact_schema_version"] == 1
    assert actual["application_id"] == 1196437808
    assert actual["user_version"] == 10300
    assert actual["integrity"] == "ok"
    assert actual["foreign_key_errors"] == []
    assert actual["table_names"] == manifest["table_names"]
    assert actual["columns"] == {
        name: [tuple(column) for column in columns] for name, columns in manifest["columns"].items()
    }
    assert actual["constraints"] == manifest["constraints"]
    assert actual["contents"] == [
        (
            "findings",
            "features",
            "findings",
            "Validation findings",
            "2000-01-01T00:00:00.000Z",
            2180,
        ),
        (
            "validation_result",
            "attributes",
            "validation_result",
            "Result provenance",
            "2000-01-01T00:00:00.000Z",
            None,
        ),
    ]
    assert actual["geometry_columns"] == [("findings", "geom", "POINT", 2180, 0, 0)]
    assert [
        (srs_id, organization, authority) for srs_id, organization, authority, _ in actual["crs"]
    ] == [
        (-1, "NONE", -1),
        (0, "NONE", 0),
        (2180, "EPSG", 2180),
        (4326, "EPSG", 4326),
    ]
    for srs_id, organization, authority, definition in actual["crs"]:
        if organization == "EPSG":
            assert srs_id == authority
            assert CRS.from_wkt(definition).equals(CRS.from_epsg(srs_id))
    assert pyogrio.read_info(destination, layer="findings")["geometry_type"] == "Point"

    result_row = actual["result"]
    assert len(result_row) == 1
    provenance = result.provenance
    assert result_row[0][:-1] == (
        1,
        1,
        result.result_schema_version,
        result.verdict.value,
        f"sha256:{sha256(serialize_validation_result_json(result)).hexdigest()}",
        provenance.delivery_package_sha256,
        provenance.validation_contract_sha256,
        provenance.details["validation_contract_id"],
        provenance.details["validation_contract_version"],
        provenance.compatibility_fingerprint,
    )
    assert (
        json.loads(result_row[0][-1])
        == json.loads(serialize_validation_result_json(result))["provenance"]
    )
    assert result_row[0][4] == case_manifest["result_sha256"]

    assert len(actual["rows"]) == len(result.findings)
    assert len(actual["rows"]) == len(case_manifest["findings"])
    for position, (row, finding) in enumerate(zip(actual["rows"], result.findings, strict=True), 1):
        target = finding.target
        expected_point = None
        if finding.diagnostic_geometry is not None:
            x, y = cast(tuple[float, float], finding.diagnostic_geometry["coordinates"])
            expected_point = (2180, x, y)
        feature_ref = target.get("feature_ref")
        assert row[:10] == (
            position,
            finding.finding_id,
            finding.rule_id,
            finding.severity.value,
            finding.message,
            finding.suggested_action,
            target["kind"],
            target.get("layer"),
            target.get("field"),
            feature_ref["index"] if isinstance(feature_ref, Mapping) else None,
        )
        assert row[-1] == expected_point
        assert json.loads(row[10]) == dict(target)
        assert json.loads(row[11]) == dict(finding.details)
        assert {
            "finding_id": row[1],
            "rule_id": row[2],
            "severity": row[3],
            "target": json.loads(row[10]),
            "details": json.loads(row[11]),
            "point": list(row[-1][1:]) if row[-1] is not None else None,
        } == case_manifest["findings"][position - 1]
    assert (len(actual["rows"]) == 0) is (case == "pass")


def test_point_and_null_geometry_survive_in_canonical_order(tmp_path: Path) -> None:
    package = tmp_path / "delivery.gpkg"
    pyogrio.raw.write(
        package,
        np.asarray([to_wkb(Point(11, 5))], dtype=object),
        [np.asarray([1], dtype=np.int64)],
        ["sequence"],
        layer="features",
        driver="GPKG",
        geometry_type="Point",
        crs="EPSG:2180",
        layer_options={"SPATIAL_INDEX": "NO"},
    )
    contract = b"""\
schema_version: 1
contract_id: gpkg-projection
contract_version: 1.0.0
expected_crs: EPSG:2180
boundary: {bbox: [0, 0, 10, 10]}
rules:
  - rule_id: features_required
    type: required_layers
    severity: error
    suggested_action: Add features.
    config: {layers: [features]}
  - rule_id: crs_present
    type: crs_present
    severity: error
    suggested_action: Set CRS.
    config: {layer: features}
  - rule_id: crs_matches
    type: crs_matches
    severity: error
    suggested_action: Use expected CRS.
    config: {layer: features}
  - rule_id: geometry_not_empty
    type: geometry_not_empty
    severity: error
    suggested_action: Add geometry.
    config: {layer: features}
  - rule_id: geometry_valid
    type: geometry_valid
    severity: error
    suggested_action: Repair geometry.
    config: {layer: features}
  - rule_id: coordinate_range
    type: coordinate_range
    severity: error
    suggested_action: Fix coordinates.
    config: {layer: features}
  - rule_id: missing_layer
    type: required_layers
    severity: warning
    suggested_action: Add the missing layer.
    config: {layers: [missing]}
"""
    result = validate_delivery_package(
        package.read_bytes(),
        contract,
        resource_budget=ResourceBudget.phase01_local_v1(),
        execution_control=ExecutionControl(10),
    )
    assert result.verdict is Verdict.FAIL
    assert len(result.findings) == 2

    destination = tmp_path / "findings.gpkg"
    write_findings_geopackage(result, destination)
    rows = inspect_findings(destination)["rows"]
    assert [row[1] for row in rows] == [finding.finding_id for finding in result.findings]
    expected_points: list[tuple[int, float, float] | None] = []
    for finding in result.findings:
        if finding.diagnostic_geometry is None:
            expected_points.append(None)
        else:
            x, y = cast(tuple[float, float], finding.diagnostic_geometry["coordinates"])
            expected_points.append((2180, x, y))
    assert [row[-1] for row in rows] == expected_points


def test_writer_failure_preserves_existing_artifact_and_verdict(tmp_path: Path) -> None:
    result = _result("fail")
    destination = tmp_path / "findings.gpkg"
    destination.write_bytes(b"original")

    with pytest.raises(ArtifactGenerationError) as error:
        write_findings_geopackage(result, destination)

    assert error.value.artifact_kind == "findings_geopackage"
    assert error.value.code == "artifact_exists"
    assert destination.read_bytes() == b"original"
    assert result.verdict is Verdict.FAIL
    write_findings_geopackage(result, destination, replace=True)
    assert inspect_findings(destination)["rows"]
    with pytest.raises(ArtifactGenerationError):
        write_findings_geopackage(cast(ValidationResult, object()), tmp_path / "bad.gpkg")


def test_install_failure_preserves_existing_artifact_and_cleans_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _result("fail")
    destination = tmp_path / "findings.gpkg"
    destination.write_bytes(b"original")

    def deny_replace(_source: Path, _destination: Path) -> None:
        raise OSError("injected failure")

    monkeypatch.setattr("geolint_core._findings_geopackage.os.replace", deny_replace)
    with pytest.raises(ArtifactGenerationError) as error:
        write_findings_geopackage(result, destination, replace=True)

    assert error.value.code == "findings_geopackage_failed"
    assert destination.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [destination]
    assert result.verdict is Verdict.FAIL


@pytest.mark.parametrize("case,exit_code", [("pass", 0), ("fail", 1)])
def test_cli_explicit_findings_artifact(tmp_path: Path, case: str, exit_code: int) -> None:
    destination = tmp_path / "findings.gpkg"
    cli_result = CliRunner().invoke(
        cli,
        [
            "validate",
            str(CORPUS / "point.gpkg"),
            "--contract",
            str(CORPUS / f"{case}.yml"),
            "--findings",
            str(destination),
        ],
    )
    assert cli_result.exit_code == exit_code
    assert cli_result.stdout_bytes == serialize_validation_result_json(_result(case))
    assert len(inspect_findings(destination)["rows"]) == len(_result(case).findings)


def test_cli_artifact_failure_preserves_completed_verdict(tmp_path: Path) -> None:
    destination = tmp_path / "findings.gpkg"
    destination.write_bytes(b"existing")
    result = CliRunner().invoke(
        cli,
        [
            "validate",
            str(CORPUS / "point.gpkg"),
            "--contract",
            str(CORPUS / "fail.yml"),
            "--findings",
            str(destination),
        ],
    )
    assert result.exit_code == 5
    assert destination.read_bytes() == b"existing"


def test_cli_generation_failure_keeps_completed_json_and_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_after_validation(
        _result: ValidationResult, _destination: Path, *, replace: bool
    ) -> None:
        raise ArtifactGenerationError(
            "findings_geopackage_failed",
            "The Findings GeoPackage could not be created.",
            artifact_kind="findings_geopackage",
        )

    monkeypatch.setattr("geolint_cli.main.write_findings_geopackage", fail_after_validation)
    destination = tmp_path / "findings.gpkg"
    cli_result = CliRunner().invoke(
        cli,
        [
            "validate",
            str(CORPUS / "point.gpkg"),
            "--contract",
            str(CORPUS / "fail.yml"),
            "--findings",
            str(destination),
        ],
    )
    assert cli_result.exit_code == 5
    assert cli_result.stdout_bytes == serialize_validation_result_json(_result("fail"))
    assert b"Completed Verdict: FAIL" in cli_result.stderr_bytes
    assert not destination.exists()
