from __future__ import annotations

import json
import os
from hashlib import sha256
from pathlib import Path
from typing import cast

import pyogrio
import pytest
from click.testing import CliRunner
from pyproj import CRS
from shapely.geometry import Point

from geolint_cli.main import click_cli as cli
from geolint_core import (
    ArtifactGenerationError,
    CommitState,
    DatasetTarget,
    FeatureTarget,
    FieldTarget,
    FindingTarget,
    LayerTarget,
    ValidationResult,
    Verdict,
    serialize_validation_result_json,
)
from geolint_core import Point as DiagnosticPoint
from gpkg_inspector import inspect_findings
from support.artifacts import publish_findings_geopackage
from support.contracts import contract, rule
from support.dataset_artifacts import Layer, geopackage
from support.validation import validate

CORPUS = Path(__file__).parent / "corpus" / "json_v1"


def _case(case: str) -> tuple[bytes, bytes]:
    return (CORPUS / "point.gpkg").read_bytes(), (CORPUS / f"{case}.yml").read_bytes()


@pytest.mark.parametrize("case", ["pass", "nonblocking", "fail", "not_evaluated"])
def test_corpus_findings_projection_is_logically_complete(tmp_path: Path, case: str) -> None:
    result = validate(*_case(case))
    destination = tmp_path / "findings.gpkg"

    publish_findings_geopackage(result, destination)

    actual = inspect_findings(destination)
    manifest = json.loads((Path(__file__).parent / "corpus" / "gpkg_v2.json").read_text())
    case_manifest = manifest["cases"][case]
    assert manifest["artifact_schema_version"] == 2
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
        2,
        json.loads(serialize_validation_result_json(result))["result_schema_version"],
        result.verdict.value,
        f"sha256:{sha256(serialize_validation_result_json(result)).hexdigest()}",
        provenance.dataset_artifact_sha256,
        provenance.validation_contract_sha256,
        provenance.validation_contract_id,
        provenance.validation_contract_version,
        provenance.compatibility_fingerprint,
    )
    assert (
        json.loads(result_row[0][-1])
        == json.loads(serialize_validation_result_json(result))["provenance"]
    )
    assert result_row[0][4] == case_manifest["result_sha256"]

    assert len(actual["rows"]) == len(result.findings)
    assert len(actual["rows"]) == len(case_manifest["findings"])
    documents = json.loads(serialize_validation_result_json(result))["findings"]
    for position, (row, finding, document) in enumerate(
        zip(actual["rows"], result.findings, documents, strict=True), 1
    ):
        assert row[:10] == (
            position,
            finding.finding_id,
            finding.rule_id,
            finding.severity.value,
            finding.message,
            finding.suggested_action,
            *_target_columns(finding.target),
        )
        assert row[-1] == _expected_point(finding.diagnostic_geometry)
        assert json.loads(row[10]) == document["target"]
        assert json.loads(row[11]) == document["details"]
        assert {
            "finding_id": row[1],
            "rule_id": row[2],
            "severity": row[3],
            "target": json.loads(row[10]),
            "details": json.loads(row[11]),
            "point": list(row[-1][1:]) if row[-1] is not None else None,
        } == case_manifest["findings"][position - 1]
    assert (len(actual["rows"]) == 0) is (case == "pass")


def _target_columns(target: FindingTarget) -> tuple[str, str | None, str | None, int | None]:
    match target:
        case DatasetTarget():
            return ("dataset", None, None, None)
        case LayerTarget(layer=layer):
            return ("layer", layer, None, None)
        case FieldTarget(layer=layer, field=field):
            return ("field", layer, field, None)
        case FeatureTarget(layer=layer, index=index):
            return ("feature", layer, None, index)
        case _:
            raise AssertionError(target)


def _expected_point(point: DiagnosticPoint | None) -> tuple[int, float, float] | None:
    return None if point is None else (2180, point.x, point.y)


def test_point_and_null_geometry_survive_in_canonical_order(tmp_path: Path) -> None:
    package = geopackage(
        tmp_path / "delivery.gpkg",
        Layer("features", {"sequence": [1]}, [Point(11, 5)], geometry_type="Point"),
        spatial_index=False,
    )
    result = validate(
        package,
        contract(
            rule("features_required", "required_layers", "{layers: [features]}"),
            rule("crs_present", "crs_present", "{layer: features}", suggested_action="Set CRS."),
            rule(
                "crs_matches",
                "crs_matches",
                "{layer: features}",
                suggested_action="Use expected CRS.",
            ),
            rule(
                "geometry_not_empty",
                "geometry_not_empty",
                "{layer: features}",
                suggested_action="Add geometry.",
            ),
            rule(
                "geometry_valid",
                "geometry_valid",
                "{layer: features}",
                suggested_action="Repair geometry.",
            ),
            rule(
                "coordinate_range",
                "coordinate_range",
                "{layer: features}",
                suggested_action="Fix coordinates.",
            ),
            rule(
                "missing_layer",
                "required_layers",
                "{layers: [missing]}",
                severity="warning",
                suggested_action="Add the missing layer.",
            ),
            contract_id="gpkg-projection",
            boundary="{bbox: [0, 0, 10, 10]}",
        ),
    )
    assert result.verdict is Verdict.FAIL
    assert len(result.findings) == 2

    destination = tmp_path / "findings.gpkg"
    publish_findings_geopackage(result, destination)
    rows = inspect_findings(destination)["rows"]
    assert [row[1] for row in rows] == [finding.finding_id for finding in result.findings]
    assert [row[-1] for row in rows] == [
        _expected_point(finding.diagnostic_geometry) for finding in result.findings
    ]


def test_writer_failure_preserves_existing_artifact_and_verdict(tmp_path: Path) -> None:
    result = validate(*_case("fail"))
    destination = tmp_path / "findings.gpkg"
    destination.write_bytes(b"original")

    with pytest.raises(ArtifactGenerationError) as error:
        publish_findings_geopackage(result, destination)

    assert error.value.artifact_kind == "findings_geopackage"
    assert error.value.code == "invalid_artifact_destination"
    assert destination.read_bytes() == b"original"
    assert result.verdict is Verdict.FAIL
    publish_findings_geopackage(result, destination, replace=True)
    assert inspect_findings(destination)["rows"]
    with pytest.raises(ArtifactGenerationError):
        publish_findings_geopackage(cast(ValidationResult, object()), tmp_path / "bad.gpkg")


def test_install_failure_preserves_existing_artifact_and_cleans_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = validate(*_case("fail"))
    destination = tmp_path / "findings.gpkg"
    destination.write_bytes(b"original")

    def deny_replace(_source: Path, _destination: Path) -> None:
        raise OSError("injected failure")

    monkeypatch.setattr(os, "replace", deny_replace)
    with pytest.raises(ArtifactGenerationError) as error:
        publish_findings_geopackage(result, destination, replace=True)

    assert error.value.code == "findings_geopackage_failed"
    assert error.value.commit_state == CommitState(
        Verdict.FAIL, json_committed=True, findings_committed=False
    )
    assert destination.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [destination]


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
    assert cli_result.stdout_bytes == serialize_validation_result_json(validate(*_case(case)))
    assert len(inspect_findings(destination)["rows"]) == len(validate(*_case(case)).findings)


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
    read_only_directory: Path,
) -> None:
    cli_result = CliRunner().invoke(
        cli,
        [
            "validate",
            str(CORPUS / "point.gpkg"),
            "--contract",
            str(CORPUS / "fail.yml"),
            "--findings",
            str(read_only_directory / "findings.gpkg"),
        ],
    )
    assert cli_result.exit_code == 5
    assert cli_result.stdout_bytes == serialize_validation_result_json(validate(*_case("fail")))
    assert b"Completed Verdict: FAIL" in cli_result.stderr_bytes
    assert list(read_only_directory.iterdir()) == []
