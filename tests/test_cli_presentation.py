from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from click.testing import CliRunner
from shapely.geometry import LineString

from geolint_cli._validation import run_local_validation
from geolint_cli.main import click_cli
from geolint_core import (
    ArtifactGenerationError,
    CancellationToken,
    ExecutionControl,
    Finding,
    ResourceBudget,
    Severity,
    TechnicalFailure,
    ValidationResult,
    Verdict,
)
from support.contracts import contract, rule
from support.dataset_artifacts import Layer, geopackage

CORPUS = Path(__file__).parent / "corpus" / "json_v1"


def _args(case: str = "pass") -> list[str]:
    return ["validate", str(CORPUS / "point.gpkg"), "-c", str(CORPUS / f"{case}.yml")]


@pytest.mark.parametrize("case,verdict", [("pass", "PASS"), ("fail", "FAIL")])
def test_always_status_renders_bounded_result_only_on_stderr(case: str, verdict: str) -> None:
    result = CliRunner().invoke(click_cli, [*_args(case), "--status", "always"])

    assert result.exit_code == (0 if case == "pass" else 1)
    assert result.stdout_bytes == (CORPUS / f"{case}.json").read_bytes()
    assert f"Verdict: {verdict}".encode() in result.stderr_bytes
    assert b"Validation Contract:" in result.stderr_bytes
    assert b"Complete Findings: canonical JSON on stdout" in result.stderr_bytes
    assert (b"F000001" in result.stderr_bytes) == (case == "fail")


def test_never_status_suppresses_report_but_not_errors() -> None:
    success = CliRunner().invoke(click_cli, [*_args(), "--status", "never"])
    failed = CliRunner().invoke(
        click_cli,
        ["validate", "missing.gpkg", "-c", "missing.yml", "--status", "never"],
    )

    assert success.exit_code == 0
    assert success.stderr_bytes == b""
    assert failed.exit_code == 3
    assert failed.stderr_bytes == b"Validation Contract could not be read.\n"


def test_structured_configuration_diagnostic() -> None:
    result = CliRunner().invoke(
        click_cli, [*_args(), "--error-format", "json", "--limit", "max_layers=0"]
    )
    diagnostic = json.loads(result.stderr_bytes)

    assert result.exit_code == 64
    assert result.stdout_bytes == b""
    assert diagnostic == {
        "cli_error_schema_version": 1,
        "exit_code": 64,
        "kind": "cli_configuration_error",
        "code": "invalid_execution_profile",
        "message": "Resource Budget override is invalid.",
        "suggested_action": "Correct the Execution Profile or overrides.",
        "details": {},
    }
    assert result.stderr_bytes.endswith(b"\n")
    assert result.stderr_bytes.count(b"\n") == 1


def test_structured_contract_issues_preserve_order_and_are_bounded(tmp_path: Path) -> None:
    contract = tmp_path / "invalid.yml"
    contract.write_text("not: a contract\n")
    result = CliRunner().invoke(
        click_cli,
        ["validate", str(CORPUS / "point.gpkg"), "-c", str(contract), "--error-format", "json"],
    )
    diagnostic = json.loads(result.stderr_bytes)

    assert result.exit_code == 3
    assert result.stdout_bytes == b""
    assert diagnostic["kind"] == "contract_validation_failure"
    assert diagnostic["code"] == "contract_validation_failed"
    assert diagnostic["details"]["diagnostics"]
    assert diagnostic["details"]["diagnostics"][0]["message"] != "Validation Contract issue."
    assert str(tmp_path) not in result.stderr


def test_structured_contract_error_carries_complete_ordered_issue_list(tmp_path: Path) -> None:
    contract = tmp_path / "invalid.yml"
    contract.write_text("".join(f"extra_{index}: value\n" for index in range(25)))
    result = CliRunner().invoke(
        click_cli,
        ["validate", str(CORPUS / "point.gpkg"), "-c", str(contract), "--error-format", "json"],
    )
    diagnostics = json.loads(result.stderr_bytes)["details"]["diagnostics"]

    assert result.exit_code == 3
    assert sum(item["code"] == "unknown_field" for item in diagnostics) == 25
    assert len(diagnostics) >= 25


def test_structured_error_is_the_only_stderr_output_with_forced_status(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        click_cli,
        [
            "validate",
            str(CORPUS / "point.gpkg"),
            "-c",
            str(tmp_path / "absent.yml"),
            "--status",
            "always",
            "--error-format",
            "json",
        ],
    )

    assert result.exit_code == 3
    assert result.stderr_bytes.count(b"\n") == 1
    assert json.loads(result.stderr_bytes)["kind"] == "contract_access_failure"


def test_structured_contract_path_redacts_invalid_key(tmp_path: Path) -> None:
    contract = tmp_path / "invalid.yml"
    contract.write_text("token=/private/secret: bad\n")
    result = CliRunner().invoke(
        click_cli,
        ["validate", str(CORPUS / "point.gpkg"), "-c", str(contract), "--error-format", "json"],
    )
    diagnostic = json.loads(result.stderr_bytes)

    assert result.exit_code == 3
    assert b"/private/secret" not in result.stderr_bytes
    assert diagnostic["details"]["diagnostics"]


def test_parser_errors_remain_text_even_when_json_was_requested() -> None:
    result = CliRunner().invoke(click_cli, ["validate", "--error-format", "json"])

    assert result.exit_code == 64
    assert result.stdout_bytes == b""
    assert b"Missing argument" in result.stderr_bytes
    assert b"cli_error_schema_version" not in result.stderr_bytes


def test_version_exits_successfully() -> None:
    result = CliRunner().invoke(click_cli, ["--version"])

    assert result.exit_code == 0
    assert b"0.1.0" in result.stdout_bytes


@pytest.mark.parametrize(
    "source,exit_code,code",
    [(b"unsupported", 4, "unsupported_package_format"), (b"", 2, "delivery_package_access_failed")],
)
def test_structured_package_errors(
    source: bytes, exit_code: int, code: str, tmp_path: Path
) -> None:
    package = tmp_path / "source.bin"
    package.write_bytes(source)
    result = CliRunner().invoke(
        click_cli,
        ["validate", str(package), "-c", str(CORPUS / "pass.yml"), "--error-format", "json"],
    )
    diagnostic = json.loads(result.stderr_bytes)

    assert result.exit_code == exit_code
    assert diagnostic["exit_code"] == exit_code
    assert diagnostic["code"] == code
    assert str(tmp_path) not in result.stderr


def test_artifact_failure_has_priority_and_reports_committed_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_findings(*_args: object, **_kwargs: object) -> None:
        raise ArtifactGenerationError(
            "findings_geopackage_failed",
            "The Findings GeoPackage could not be created.",
            artifact_kind="findings_geopackage",
        )

    monkeypatch.setattr("geolint_cli.main.write_findings_geopackage", fail_findings)
    json_path = tmp_path / "result.json"
    result = CliRunner().invoke(
        click_cli,
        [
            *_args("fail"),
            "--json",
            str(json_path),
            "--findings",
            str(tmp_path / "out.gpkg"),
            "--error-format",
            "json",
        ],
    )
    diagnostic = json.loads(result.stderr_bytes)

    assert result.exit_code == 5
    assert result.stdout_bytes == b""
    assert diagnostic["kind"] == "artifact_generation_failure"
    assert diagnostic["details"] == {
        "verdict": "fail",
        "json_committed": True,
        "findings_committed": False,
    }
    assert json_path.read_bytes() == (CORPUS / "fail.json").read_bytes()


def test_status_previews_at_most_ten_blocking_findings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import geolint_cli.main as main

    def many_findings(
        delivery_package_path: Path,
        contract_path: Path,
        *,
        resource_budget: ResourceBudget,
        execution_control: ExecutionControl,
        cancellation_token: CancellationToken | None = None,
    ) -> ValidationResult:
        result = run_local_validation(
            delivery_package_path,
            contract_path,
            resource_budget=resource_budget,
            execution_control=execution_control,
            cancellation_token=cancellation_token,
        )
        finding = Finding(
            finding_id="F000001",
            rule_id="missing_cafe",
            severity=Severity.ERROR,
            message="Missing layer.",
            suggested_action="Add layer.",
            target={"kind": "layer"},
            details={},
        )
        findings = tuple(replace(finding, finding_id=f"F{index:06d}") for index in range(1, 13))
        summary = dict(result.summary)
        summary.update(findings_total=12, findings_blocking=12, findings_error=12)
        return replace(result, verdict=Verdict.FAIL, findings=findings, summary=summary)

    monkeypatch.setattr(main, "run_local_validation", many_findings)
    result = CliRunner().invoke(
        click_cli,
        [*_args(), "--status", "always", "--json", "-"],
    )

    assert result.exit_code == 1
    assert b"F000010" in result.stderr_bytes
    assert b"F000011" not in result.stderr_bytes
    assert b"Preview truncated: 2 more Findings." in result.stderr_bytes


def test_structured_cancellation_has_no_result(monkeypatch: pytest.MonkeyPatch) -> None:
    def cancelled(*_args: object, **_kwargs: object) -> ValidationResult:
        raise TechnicalFailure("validation_cancelled")

    monkeypatch.setattr("geolint_cli.main.run_local_validation", cancelled)
    result = CliRunner().invoke(
        click_cli,
        [*_args(), "--error-format", "json"],
    )
    diagnostic = json.loads(result.stderr_bytes)

    assert result.exit_code == 130
    assert result.stdout_bytes == b""
    assert diagnostic["kind"] == "interrupted"
    assert diagnostic["code"] == "validation_cancelled"


def _two_missing_layers(tmp_path: Path) -> list[str]:
    package = tmp_path / "lines.gpkg"
    contract_path = tmp_path / "contract.yml"
    geopackage(package, Layer("lines", {"value": ["a"]}))
    contract_path.write_bytes(
        contract(rule("required_layers", "required_layers", "{layers: [missing_a, missing_b]}"))
    )
    return ["validate", str(package), "-c", str(contract_path)]


def _far_endpoints(tmp_path: Path) -> list[str]:
    package = tmp_path / "endpoints.gpkg"
    contract_path = tmp_path / "contract.yml"
    geopackage(
        package,
        Layer("lines", geometries=[LineString([(0, 0), (10, 0)])], geometry_type="LineString"),
        Layer("targets", geometries=[LineString([(0, 10), (10, 10)])], geometry_type="LineString"),
    )
    contract_path.write_bytes(
        contract(
            rule(
                "near",
                "endpoint_near_feature",
                "{line_layer: lines, target_layer: targets, max_distance_m: 1}",
            ),
            *(
                rule(f"{rule_type}_{layer}", rule_type, f"{{layer: {layer}}}")
                for layer in ("lines", "targets")
                for rule_type in (
                    "crs_present",
                    "crs_matches",
                    "geometry_not_empty",
                    "geometry_valid",
                )
            ),
            rule("layers_required", "required_layers", "{layers: [lines, targets]}"),
        )
    )
    return ["validate", str(package), "-c", str(contract_path)]


@pytest.mark.parametrize(
    ("inputs", "limit"),
    [
        (_two_missing_layers, "max_findings"),
        (_far_endpoints, "max_spatial_candidate_pairs_per_rule"),
    ],
)
def test_a_limit_failure_names_the_limit_and_its_configured_value(
    tmp_path: Path, inputs: Callable[[Path], list[str]], limit: str
) -> None:
    arguments = [*inputs(tmp_path), "--limit", f"{limit}=1"]

    text = CliRunner().invoke(click_cli, arguments)
    structured = CliRunner().invoke(click_cli, [*arguments, "--error-format", "json"])

    assert (text.exit_code, structured.exit_code) == (2, 2)
    assert text.stdout_bytes == structured.stdout_bytes == b""
    assert (
        text.stderr_bytes
        == (
            f"Validation exceeds a configured resource limit. [limit={limit}, configured_value=1]\n"
        ).encode()
    )
    assert json.loads(structured.stderr_bytes) == {
        "cli_error_schema_version": 1,
        "exit_code": 2,
        "kind": "technical_failure",
        "code": "validation_work_limit_exceeded",
        "message": "Validation exceeds a configured resource limit.",
        "suggested_action": "Inspect the Delivery Package and execution limits.",
        "details": {"limit": limit, "configured_value": 1},
    }


def test_core_technical_failure_facts_are_only_bounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    operation = "tab\there/" + "x" * 300

    def fail(*_args: object, **_kwargs: object) -> ValidationResult:
        raise TechnicalFailure(
            "validation_engine_failed",
            details={"operation": operation, "nested": {"a": {"b": {"c": {"d": 1}}}}},
        )

    monkeypatch.setattr("geolint_cli.main.run_local_validation", fail)
    result = CliRunner().invoke(click_cli, [*_args(), "--error-format", "json"])
    diagnostic = json.loads(result.stderr_bytes)

    assert result.exit_code == 2
    assert diagnostic["message"] == "Validation engine could not complete an operation."
    assert diagnostic["details"] == {
        "operation": "tab here/" + "x" * 231 + "…",
        "nested": {"a": {"b": {"c": None}}},
    }


def test_serialization_failure_is_an_artifact_failure_with_verdict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_serialization(_result: ValidationResult) -> bytes:
        raise ValueError("token=/private/secret")

    monkeypatch.setattr("geolint_cli.main.serialize_validation_result_json", fail_serialization)
    result = CliRunner().invoke(click_cli, [*_args("fail"), "--error-format", "json"])
    diagnostic = json.loads(result.stderr_bytes)

    assert result.exit_code == 5
    assert result.stdout_bytes == b""
    assert diagnostic["details"]["verdict"] == "fail"
    assert diagnostic["code"] == "validation_result_json_failed"
    assert b"secret" not in result.stderr_bytes
