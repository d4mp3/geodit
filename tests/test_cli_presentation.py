from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from click.testing import CliRunner
from shapely.geometry import LineString, Point

import geolint_core
from geolint_cli.main import click_cli
from geolint_core import (
    ArtifactGenerationError,
    CommitState,
    PublicationPlan,
    TechnicalFailure,
    ValidationResult,
)
from support.contracts import contract, rule
from support.dataset_artifacts import Layer, geopackage
from support.interrupts import InterruptingStdin
from support.validation import validate

CORPUS = Path(__file__).parent / "corpus" / "json_v1"


def _args(case: str = "pass") -> list[str]:
    return ["validate", str(CORPUS / "point.gpkg"), "-c", str(CORPUS / f"{case}.yml")]


@pytest.mark.parametrize("case,verdict", [("pass", "PASS"), ("fail", "FAIL")])
def test_always_status_renders_bounded_result_only_on_stderr(case: str, verdict: str) -> None:
    result = CliRunner().invoke(click_cli, [*_args(case), "--status", "always"])

    assert result.exit_code == (0 if case == "pass" else 1)
    assert result.stdout_bytes == (CORPUS / f"{case}.json").read_bytes()
    assert result.stderr.splitlines()[0] == "Validating Dataset Artifact…"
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
        "cli_error_schema_version": 2,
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
    assert b"0.2.0" in result.stdout_bytes


@pytest.mark.parametrize(
    "source,exit_code,code",
    [
        (b"unsupported", 4, "unsupported_dataset_artifact_format"),
        (b"", 2, "dataset_artifact_access_failed"),
    ],
)
def test_structured_dataset_artifact_errors(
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
    tmp_path: Path, read_only_directory: Path
) -> None:
    json_path = tmp_path / "result.json"
    result = CliRunner().invoke(
        click_cli,
        [
            *_args("fail"),
            "--json",
            str(json_path),
            "--findings",
            str(read_only_directory / "out.gpkg"),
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


def test_status_previews_at_most_ten_blocking_findings(tmp_path: Path) -> None:
    package = tmp_path / "lines.gpkg"
    contract_path = tmp_path / "contract.yml"
    geopackage(package, Layer("lines", {"value": ["a"]}))
    layers = ", ".join(f"missing_{index:02d}" for index in range(12))
    contract_path.write_bytes(
        contract(rule("required_layers", "required_layers", f"{{layers: [{layers}]}}"))
    )
    result = CliRunner().invoke(
        click_cli,
        ["validate", str(package), "-c", str(contract_path), "--status", "always", "--json", "-"],
    )

    assert result.exit_code == 1
    assert b"F000010" in result.stderr_bytes
    assert b"F000011" not in result.stderr_bytes
    assert b"Preview truncated: 2 more Findings." in result.stderr_bytes


def test_status_preview_renders_layer_field_and_feature_targets(tmp_path: Path) -> None:
    package = tmp_path / "points.gpkg"
    contract_path = tmp_path / "contract.yml"
    geopackage(
        package,
        Layer("points", {"code": ["a", "a"]}, [Point(1, 1), Point(2, 2)], geometry_type="Point"),
    )
    contract_path.write_bytes(
        contract(
            rule("layers", "required_layers", "{layers: [points, roads]}"),
            rule("columns", "required_columns", "{layer: points, columns: [code, name]}"),
            rule("unique", "unique_values", "{layer: points, field: code, null_policy: reject}"),
        )
    )
    result = CliRunner().invoke(
        click_cli,
        ["validate", str(package), "-c", str(contract_path), "--status", "always", "--json", "-"],
    )

    assert result.exit_code == 1
    assert result.stderr.splitlines()[5:9] == [
        "F000001 [error] layers (kind=layer, layer=roads): Required layer 'roads' is missing. "
        "Action: Correct the Dataset.",
        "F000002 [error] columns (kind=field, layer=points, field=name): Required column 'name' "
        "is missing from layer 'points'. Action: Correct the Dataset.",
        "F000003 [error] unique (kind=feature, layer=points, feature_ref={'index': 0}): Field "
        "'code' in layer 'points' contains a duplicate value. Action: Correct the Dataset.",
        "F000004 [error] unique (kind=feature, layer=points, feature_ref={'index': 1}): Field "
        "'code' in layer 'points' contains a duplicate value. Action: Correct the Dataset.",
    ]


def test_status_preview_renders_a_dataset_target_as_the_result_document_names_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # No built-in Rule emits a Finding about the Dataset as a whole, so one is added to a
    # real result at the public core function.
    baseline = validate((CORPUS / "point.gpkg").read_bytes(), (CORPUS / "pass.yml").read_bytes())
    rule_id = baseline.rule_outcomes[0].rule_id
    finding = geolint_core.Finding(
        finding_id="F000001",
        rule_id=rule_id,
        severity=geolint_core.Severity.WARNING,
        message="Dataset-level observation.",
        suggested_action="Review the Dataset.",
        target=geolint_core.DatasetTarget(),
        details={},
    )
    result_with_dataset_finding = replace(
        baseline,
        findings=(finding,),
        summary=replace(baseline.summary, findings_total=1, findings_warning=1),
        rule_outcomes=tuple(
            replace(outcome, finding_count=1) if outcome.rule_id == rule_id else outcome
            for outcome in baseline.rule_outcomes
        ),
    )
    monkeypatch.setattr(
        geolint_core,
        "validate_dataset_artifact",
        lambda *_args, **_kwargs: result_with_dataset_finding,
    )

    result = CliRunner().invoke(click_cli, [*_args(), "--status", "always"])

    assert result.exit_code == 0
    assert json.loads(result.stdout_bytes)["findings"][0]["target"] == {"kind": "dataset"}
    assert (
        f"F000001 [warning] {rule_id} (kind=dataset): Dataset-level observation." in result.stderr
    )


def test_structured_cancellation_has_no_result() -> None:
    result = CliRunner().invoke(
        click_cli,
        ["validate", "-", "-c", str(CORPUS / "pass.yml"), "--error-format", "json"],
        input=InterruptingStdin((CORPUS / "point.gpkg").read_bytes()),
    )
    diagnostic = json.loads(result.stderr_bytes)

    assert result.exit_code == 130
    assert result.stdout_bytes == b""
    assert diagnostic["kind"] == "interrupted"
    assert diagnostic["category"] == "cancelled"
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
        "cli_error_schema_version": 2,
        "exit_code": 2,
        "kind": "technical_failure",
        "category": "limit_exceeded",
        "code": "validation_work_limit_exceeded",
        "message": "Validation exceeds a configured resource limit.",
        "suggested_action": "Inspect the Dataset Artifact and execution limits.",
        "details": {"limit": limit, "configured_value": 1},
    }


def test_core_technical_failure_facts_are_only_bounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    operation = "tab\there/" + "x" * 300

    def fail(*_args: object, **_kwargs: object) -> None:
        raise TechnicalFailure(
            "validation_engine_failed",
            details={"operation": operation, "nested": {"a": {"b": {"c": {"d": 1}}}}},
        )

    monkeypatch.setattr(geolint_core, "validate_dataset_artifact", fail)
    result = CliRunner().invoke(click_cli, [*_args(), "--error-format", "json"])
    diagnostic = json.loads(result.stderr_bytes)

    assert result.exit_code == 2
    assert diagnostic["message"] == "Validation engine could not complete an operation."
    assert diagnostic["details"] == {
        "operation": "tab here/" + "x" * 231 + "…",
        "nested": {"a": {"b": {"c": None}}},
    }


def test_a_publication_failure_is_rendered_with_the_commit_state_the_core_reports(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_publication(_plan: PublicationPlan, result: ValidationResult) -> CommitState:
        raise ArtifactGenerationError(
            "invalid_result_value",
            "The Validation Result cannot be serialized as JSON.",
            artifact_kind="validation_result_json",
            commit_state=CommitState(
                result.verdict, json_committed=False, findings_committed=False
            ),
        )

    monkeypatch.setattr(geolint_core, "publish_validation_result", fail_publication)
    result = CliRunner().invoke(click_cli, [*_args("fail"), "--error-format", "json"])
    diagnostic = json.loads(result.stderr_bytes)

    assert result.exit_code == 5
    assert result.stdout_bytes == b""
    assert diagnostic["code"] == "invalid_result_value"
    assert diagnostic["message"] == "The Validation Result cannot be serialized as JSON."
    assert diagnostic["suggested_action"] == "Choose a writable JSON destination."
    assert diagnostic["details"] == {
        "verdict": "fail",
        "json_committed": False,
        "findings_committed": False,
    }
