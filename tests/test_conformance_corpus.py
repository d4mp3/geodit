from __future__ import annotations

import json
import platform
import sys
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from subprocess import run
from sys import executable
from typing import Any

import numpy as np
import pyogrio.raw
import pyproj
import pytest
import shapely
import yaml
from click.testing import CliRunner
from pyproj import CRS
from shapely import to_wkb
from shapely.geometry import LineString, Point

from conformance_surfaces import validate_through_core_and_cli
from geolint_cli.main import click_cli
from geolint_core import (
    ContractValidationError,
    ExecutionControl,
    Finding,
    ResourceBudget,
    Severity,
    TechnicalFailure,
    ValidationResult,
    Verdict,
    serialize_validation_result_json,
    validate_delivery_package,
    write_findings_geopackage,
)
from gpkg_inspector import inspect_findings

ROOT = Path(__file__).parent / "conformance" / "v1"
MANIFEST: dict[str, Any] = json.loads((ROOT / "cases.json").read_text(encoding="utf-8"))
RULE_TYPES = {
    "required_layers",
    "required_columns",
    "field_types",
    "unique_values",
    "crs_present",
    "crs_matches",
    "geometry_not_empty",
    "geometry_valid",
    "coordinate_range",
    "within_boundary",
    "endpoint_near_feature",
}


def _hash(data: bytes) -> str:
    return f"sha256:{sha256(data).hexdigest()}"


def _assert_artifact(
    path: Path, result: ValidationResult, expected_path: Path, pytestconfig: pytest.Config
) -> None:
    actual = json.loads(json.dumps(inspect_findings(path)))
    golden = json.loads(expected_path.read_text(encoding="utf-8"))
    assert actual["application_id"] == golden["application_id"]
    assert actual["user_version"] == golden["user_version"]
    assert actual["integrity"] == golden["integrity"] == "ok"
    assert actual["foreign_key_errors"] == golden["foreign_key_errors"] == []
    for key in ("table_names", "columns", "constraints", "contents", "geometry_columns", "rows"):
        assert actual[key] == golden[key]

    row = actual["result"][0]
    expected_row = golden["result"][0]
    assert len(actual["result"]) == len(golden["result"]) == 1
    assert [row[index] for index in (0, 1, 2, 3, 5, 6, 7, 8)] == [
        expected_row[index] for index in (0, 1, 2, 3, 5, 6, 7, 8)
    ]
    canonical = serialize_validation_result_json(result)
    assert row[4] == _hash(canonical)
    assert row[9] == result.provenance.compatibility_fingerprint
    assert json.loads(row[10]) == json.loads(canonical)["provenance"]

    for actual_crs, expected_crs in zip(actual["crs"], golden["crs"], strict=True):
        assert actual_crs[:3] == expected_crs[:3]
        if actual_crs[1] == "EPSG":
            assert CRS.from_wkt(actual_crs[3]).equals(CRS.from_epsg(actual_crs[0]))
        else:
            assert actual_crs[3] == expected_crs[3]
    if (
        pytestconfig.getoption("--require-linux-certification")
        or result.provenance.compatibility_fingerprint == MANIFEST["certified_fingerprint"]
    ):
        assert actual == golden


def test_corpus_manifest_declares_every_built_in_rule_and_pinned_input() -> None:
    assert MANIFEST["corpus_version"] == 1
    assert MANIFEST["canonical_json_profile"] == "RFC 8785"
    cases = MANIFEST["cases"]
    assert len({case["id"] for case in cases}) == len(cases)
    assert set(MANIFEST["rule_types"]) == RULE_TYPES
    obligations = {obligation for case in cases for obligation in case["coverage"]}
    assert {f"rule:{name}:pass" for name in RULE_TYPES} <= obligations
    assert {f"rule:{name}:finding" for name in RULE_TYPES} <= obligations
    assert {"format:geopackage", "format:shapefile_zip"} <= obligations
    for node_ids in MANIFEST["supplemental_evidence"].values():
        for node_id in node_ids:
            path, test_name = node_id.split("::")
            source = (ROOT.parent.parent.parent / path).read_text(encoding="utf-8")
            assert f"def {test_name}(" in source
    for case in cases:
        assert case["surfaces"] == ["core", "cli"]
        assert case["purpose"]
        for key in ("package", "contract"):
            source = case[key]
            assert _hash((ROOT / source["path"]).read_bytes()) == source["sha256"]


@pytest.mark.parametrize("case", MANIFEST["cases"], ids=lambda case: case["id"])
def test_normative_case_through_public_core_and_real_cli(
    case: dict[str, Any], tmp_path: Path, pytestconfig: pytest.Config
) -> None:
    package = (ROOT / case["package"]["path"]).read_bytes()
    contract = (ROOT / case["contract"]["path"]).read_bytes()
    budget = replace(ResourceBudget.phase01_local_v1(), **case.get("budget_overrides", {}))
    expected = case["expected"]
    package_path = ROOT / case["package"]["path"]
    contract_path = ROOT / case["contract"]["path"]
    options = [
        item
        for key, value in case.get("budget_overrides", {}).items()
        for item in ("--limit", f"{key}={value}")
    ]

    if expected["family"] == "result":
        result = validate_delivery_package(
            package,
            contract,
            resource_budget=budget,
            execution_control=ExecutionControl(10),
        )
        canonical = serialize_validation_result_json(result)
        repeated = validate_delivery_package(
            package,
            contract,
            resource_budget=budget,
            execution_control=ExecutionControl(10),
        )
        cli = CliRunner().invoke(
            click_cli,
            ["validate", str(package_path), "--contract", str(contract_path), *options],
        )
        assert cli.exit_code == expected["exit_code"]
        assert cli.stderr_bytes == b""
        assert cli.stdout_bytes == canonical
        assert result.verdict.value == expected["verdict"]
        assert [finding.rule_id for finding in result.findings] == expected["finding_rule_ids"]
        declarations = yaml.safe_load(contract)["rules"]
        rule_types = {rule["rule_id"]: rule["type"] for rule in declarations}
        assert {
            f"rule:{rule_types[finding.rule_id]}:finding" for finding in result.findings
        } <= set(case["coverage"])
        if "verdict:pass" in case["coverage"] and not result.findings:
            assert all(outcome.status == "completed" for outcome in result.rule_outcomes)
        assert [finding.target["kind"] for finding in result.findings] == expected["target_kinds"]
        assert [finding.severity.value for finding in result.findings] == expected["severities"]
        assert (
            sum(outcome.status == "not_evaluated" for outcome in result.rule_outcomes)
            == expected["not_evaluated"]
        )
        if "not_evaluated_roots" in expected:
            assert {
                outcome.rule_id: list(outcome.root_blocking_finding_ids)
                for outcome in result.rule_outcomes
                if outcome.status == "not_evaluated"
            } == expected["not_evaluated_roots"]
        assert canonical == serialize_validation_result_json(repeated)
        document = json.loads(canonical)
        golden_document = json.loads((ROOT / expected["json"]).read_bytes())
        assert {key: value for key, value in document.items() if key != "provenance"} == {
            key: value for key, value in golden_document.items() if key != "provenance"
        }
        assert document["provenance"]["delivery_package_sha256"] == case["package"]["sha256"]
        assert document["provenance"]["validation_contract_sha256"] == case["contract"]["sha256"]
        compatibility = document["provenance"]["compatibility_manifest"]
        assert compatibility["platform"] == {
            "byte_order": sys.byteorder,
            "machine": platform.machine(),
            "os_family": platform.system(),
        }
        assert compatibility["python"] == {
            "implementation": platform.python_implementation(),
            "version": platform.python_version(),
        }
        assert compatibility["native_stack"] == {
            "numpy": np.__version__,
            "pyogrio": pyogrio.__version__,
            "gdal": ".".join(map(str, pyogrio.__gdal_version__)),
            "shapely": shapely.__version__,
            "geos": shapely.geos_version_string,
            "pyproj": pyproj.__version__,
            "proj": pyproj.proj_version_str,
        }
        (tmp_path / "compatibility-manifest.json").write_bytes(
            json.dumps(compatibility, sort_keys=True, indent=2).encode("utf-8")
        )
        if (
            pytestconfig.getoption("--require-linux-certification")
            or result.provenance.compatibility_fingerprint == MANIFEST["certified_fingerprint"]
        ):
            assert result.provenance.compatibility_fingerprint == MANIFEST["certified_fingerprint"]
            assert _hash(canonical) == expected["json_sha256"]
            assert canonical == (ROOT / expected["json"]).read_bytes()

        artifact = tmp_path / "findings.gpkg"
        write_findings_geopackage(result, artifact)
        _assert_artifact(artifact, result, ROOT / expected["findings"], pytestconfig)
    else:
        failure_type = (
            ContractValidationError
            if expected["family"] == "contract_validation_failure"
            else TechnicalFailure
        )
        with pytest.raises(failure_type) as error:
            validate_delivery_package(
                package,
                contract,
                resource_budget=budget,
                execution_control=ExecutionControl(10),
            )
        assert isinstance(error.value, ContractValidationError | TechnicalFailure)
        assert error.value.code == expected["code"]
        cli = CliRunner().invoke(
            click_cli,
            [
                "validate",
                str(package_path),
                "--contract",
                str(contract_path),
                "--error-format",
                "json",
                *options,
            ],
        )
        assert cli.exit_code == expected["exit_code"]
        assert cli.stdout_bytes == b""
        diagnostic = json.loads(cli.stderr_bytes)
        assert diagnostic["code"] == expected["code"]
        assert diagnostic["kind"] == expected["family"]
        assert diagnostic == json.loads((ROOT / expected["diagnostic"]).read_text(encoding="utf-8"))
        assert _hash((ROOT / expected["diagnostic"]).read_bytes()) == expected["diagnostic_sha256"]


@pytest.mark.parametrize(
    "case_id", ["baseline_gpkg", "baseline_zip", "endpoint_strict", "mismatched_crs"]
)
def test_real_cli_publishes_both_artifacts_from_corpus_case(
    case_id: str, tmp_path: Path, pytestconfig: pytest.Config
) -> None:
    case = next(item for item in MANIFEST["cases"] if item["id"] == case_id)
    expected = case["expected"]
    result = validate_delivery_package(
        (ROOT / case["package"]["path"]).read_bytes(),
        (ROOT / case["contract"]["path"]).read_bytes(),
        resource_budget=ResourceBudget.phase01_local_v1(),
        execution_control=ExecutionControl(10),
    )
    script = Path(executable).parent / ("geolint.exe" if sys.platform == "win32" else "geolint")
    canonical = serialize_validation_result_json(result)
    for execution in ("first", "repeated"):
        directory = tmp_path / execution
        directory.mkdir()
        json_path = directory / "result.json"
        findings_path = directory / "findings.gpkg"
        cli = run(
            [
                str(script),
                "validate",
                str(ROOT / case["package"]["path"]),
                "--contract",
                str(ROOT / case["contract"]["path"]),
                "--json",
                str(json_path),
                "--findings",
                str(findings_path),
                "--status",
                "never",
            ],
            capture_output=True,
            check=False,
            timeout=30,
        )

        assert cli.returncode == expected["exit_code"], cli.stderr.decode()
        assert cli.stdout == cli.stderr == b""
        assert json_path.read_bytes() == canonical
        if (
            pytestconfig.getoption("--require-linux-certification")
            or result.provenance.compatibility_fingerprint == MANIFEST["certified_fingerprint"]
        ):
            assert result.provenance.compatibility_fingerprint == MANIFEST["certified_fingerprint"]
            assert json_path.read_bytes() == (ROOT / expected["json"]).read_bytes()
        _assert_artifact(findings_path, result, ROOT / expected["findings"], pytestconfig)


def test_sufficient_budget_changes_and_repeat_runs_preserve_canonical_result() -> None:
    case = next(item for item in MANIFEST["cases"] if item["id"] == "endpoint_strict")
    package = (ROOT / case["package"]["path"]).read_bytes()
    contract = (ROOT / case["contract"]["path"]).read_bytes()
    default = ResourceBudget.phase01_local_v1()
    smaller = replace(default, max_source_bytes=len(package), max_findings=4)
    outcomes = [
        serialize_validation_result_json(
            validate_delivery_package(
                package,
                contract,
                resource_budget=budget,
                execution_control=ExecutionControl(10),
            )
        )
        for budget in (default, smaller, default)
    ]
    assert outcomes[0] == outcomes[1] == outcomes[2]


def test_baseline_formats_have_equivalent_rule_outcomes_and_findings() -> None:
    results = []
    for case_id in ("baseline_gpkg", "baseline_zip"):
        case = next(item for item in MANIFEST["cases"] if item["id"] == case_id)
        results.append(
            validate_delivery_package(
                (ROOT / case["package"]["path"]).read_bytes(),
                (ROOT / case["contract"]["path"]).read_bytes(),
                resource_budget=ResourceBudget.phase01_local_v1(),
                execution_control=ExecutionControl(10),
            )
        )
    assert results[0].verdict == results[1].verdict
    assert results[0].rule_outcomes == results[1].rule_outcomes
    assert results[0].findings == results[1].findings
    assert results[0].summary == results[1].summary


def test_reference_boundary_rejects_escape_inside_its_bbox_through_both_surfaces(
    tmp_path: Path,
) -> None:
    package_path = tmp_path / "notch.gpkg"
    for layer, geometries, field, values in (
        ("lines", [LineString([(0, 5), (10, 5)])], "line_id", ["A"]),
        ("points", [Point(0, 5), Point(10, 5)], "point_id", ["P1", "P2"]),
    ):
        pyogrio.raw.write(
            package_path,
            np.asarray([to_wkb(geometry) for geometry in geometries], dtype=object),
            [np.asarray(values, dtype=object)],
            [field],
            layer=layer,
            driver="GPKG",
            geometry_type="Unknown",
            crs="EPSG:2180",
            append=package_path.exists(),
            layer_options={"SPATIAL_INDEX": "NO"},
        )

    result = validate_through_core_and_cli(
        package_path.read_bytes(),
        (ROOT / "contracts" / "reference.yml").read_bytes(),
        resource_budget=ResourceBudget.phase01_local_v1(),
        execution_control=ExecutionControl(10),
    )

    assert result.verdict is Verdict.FAIL
    assert [finding.rule_id for finding in result.findings] == ["lines_within_boundary"]
    assert all(outcome.status == "completed" for outcome in result.rule_outcomes)


def test_public_artifact_projection_supports_package_finding_target(tmp_path: Path) -> None:
    case = next(item for item in MANIFEST["cases"] if item["id"] == "baseline_gpkg")
    baseline = validate_delivery_package(
        (ROOT / case["package"]["path"]).read_bytes(),
        (ROOT / case["contract"]["path"]).read_bytes(),
        resource_budget=ResourceBudget.phase01_local_v1(),
        execution_control=ExecutionControl(10),
    )
    finding = Finding(
        finding_id="F000001",
        rule_id="required_layers",
        severity=Severity.ERROR,
        message="Package-level observation.",
        suggested_action="Review the Delivery Package.",
        target={"kind": "package"},
        details={},
    )
    summary = dict(baseline.summary)
    summary.update(findings_total=1, findings_blocking=1, findings_error=1)
    result = replace(
        baseline,
        verdict=Verdict.FAIL,
        findings=(finding,),
        summary=summary,
        rule_outcomes=tuple(
            replace(outcome, finding_count=1) if outcome.rule_id == "required_layers" else outcome
            for outcome in baseline.rule_outcomes
        ),
    )
    destination = tmp_path / "findings.gpkg"

    write_findings_geopackage(result, destination)

    row = inspect_findings(destination)["rows"][0]
    assert row[6] == "package"
    assert json.loads(row[10]) == {"kind": "package"}
    assert row[-1] is None


@pytest.mark.skipif(
    platform.system() != "Linux" or platform.machine() != "x86_64",
    reason="Byte-exact input production is supported on Linux x86-64.",
)
def test_committed_generators_reproduce_inputs_on_certified_stack() -> None:
    for generator in ("build_packages.py", "build_contracts.py"):
        completed = run(
            [executable, str(ROOT / "generators" / generator), "--check"],
            capture_output=True,
            check=False,
        )
        assert completed.returncode == 0, completed.stderr.decode()
