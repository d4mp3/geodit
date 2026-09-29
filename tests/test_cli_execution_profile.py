from __future__ import annotations

import json
from dataclasses import fields
from pathlib import Path

import numpy as np
import pyogrio.raw
from click.testing import CliRunner

from geolint_cli.main import click_cli as cli
from geolint_core import ResourceBudget


def _inputs(tmp_path: Path) -> tuple[Path, Path]:
    package = tmp_path / "delivery.gpkg"
    contract = tmp_path / "contract.yml"
    pyogrio.raw.write(
        package,
        None,
        [np.asarray(["a"], dtype=object)],
        ["value"],
        layer="lines",
        driver="GPKG",
    )
    contract.write_bytes(b"""\
schema_version: 1
contract_id: cli-profile
contract_version: 1.0.0
expected_crs: EPSG:2180
rules:
  - rule_id: lines_required
    type: required_layers
    severity: error
    suggested_action: Add lines.
    config:
      layers: [lines]
""")
    return package, contract


def _profile() -> dict[str, object]:
    budget = ResourceBudget.phase01_local_v1()
    values = {field.name: getattr(budget, field.name) for field in fields(budget)}
    values["max_archive_uncompressed_bytes"] = values.pop("max_expanded_archive_bytes")
    return {
        "execution_profile_schema_version": 1,
        "resource_budget": values,
        "execution_control": {"max_elapsed_seconds": 600},
    }


def test_delivery_package_stdin_uses_the_same_bytes_as_a_path(tmp_path: Path) -> None:
    package, contract = _inputs(tmp_path)
    path_result = CliRunner().invoke(cli, ["validate", str(package), "-c", str(contract)])
    stdin_result = CliRunner().invoke(
        cli, ["validate", "-", "-c", str(contract)], input=package.read_bytes()
    )

    assert stdin_result.exit_code == 0
    assert stdin_result.stdout_bytes == path_result.stdout_bytes


def test_complete_custom_profile_and_explicit_overrides(tmp_path: Path) -> None:
    package, contract = _inputs(tmp_path)
    profile = tmp_path / "profile.json"
    profile.write_text(json.dumps(_profile()))

    result = CliRunner().invoke(
        cli,
        [
            "validate",
            str(package),
            "-c",
            str(contract),
            "--execution-profile",
            str(profile),
            "--limit",
            f"max_source_bytes={len(package.read_bytes())}",
            "--max-elapsed-seconds",
            "30",
        ],
    )

    assert result.exit_code == 0
    assert json.loads(result.stdout_bytes)["verdict"] == "pass"


def test_overrides_are_validated_before_contract_or_package_content(tmp_path: Path) -> None:
    package = tmp_path / "missing.gpkg"
    contract = tmp_path / "missing.yml"
    result = CliRunner().invoke(
        cli, ["validate", str(package), "-c", str(contract), "--limit", "max_layers=0"]
    )

    assert result.exit_code == 64
    assert result.stdout_bytes == b""


def test_contract_content_failure_precedes_delivery_package_read(tmp_path: Path) -> None:
    contract = tmp_path / "contract.yml"
    contract.write_bytes(b"not: a contract\n")

    result = CliRunner().invoke(
        cli, ["validate", str(tmp_path / "missing.gpkg"), "-c", str(contract)]
    )

    assert result.exit_code == 3
    assert result.stdout_bytes == b""


def test_duplicate_and_incomplete_profile_fail_before_input_reads(tmp_path: Path) -> None:
    profile = tmp_path / "profile.json"
    profile.write_text(
        '{"execution_profile_schema_version":1,"execution_profile_schema_version":1}'
    )
    args = ["validate", str(tmp_path / "missing.gpkg"), "-c", str(tmp_path / "missing.yml")]
    duplicate = CliRunner().invoke(cli, [*args, "--execution-profile", str(profile)])
    profile.write_text('{"execution_profile_schema_version":1}')
    incomplete = CliRunner().invoke(cli, [*args, "--execution-profile", str(profile)])

    assert duplicate.exit_code == 64
    assert incomplete.exit_code == 64


def test_repeated_limit_is_a_configuration_error(tmp_path: Path) -> None:
    package, contract = _inputs(tmp_path)
    result = CliRunner().invoke(
        cli,
        [
            "validate",
            str(package),
            "-c",
            str(contract),
            "--limit",
            "max_layers=32",
            "--limit",
            "max_layers=32",
        ],
    )

    assert result.exit_code == 64
    assert result.stdout_bytes == b""


def test_stdin_read_is_bounded_by_effective_source_limit(tmp_path: Path) -> None:
    package, contract = _inputs(tmp_path)
    result = CliRunner().invoke(
        cli,
        ["validate", "-", "-c", str(contract), "--limit", "max_source_bytes=10"],
        input=package.read_bytes(),
    )

    assert result.exit_code == 2
    assert result.stdout_bytes == b""
    assert result.stderr_bytes == b"Delivery Package exceeds the configured source byte limit.\n"


def test_output_preflight_precedes_contract_content_failure(tmp_path: Path) -> None:
    package, contract = _inputs(tmp_path)
    contract.write_bytes(b"invalid: contract\n")
    findings = tmp_path / "existing.gpkg"
    findings.write_bytes(b"keep")

    result = CliRunner().invoke(
        cli,
        ["validate", str(package), "-c", str(contract), "--findings", str(findings)],
    )

    assert result.exit_code == 5
    assert result.stdout_bytes == b""
    assert findings.read_bytes() == b"keep"


def test_limit_override_replaces_custom_profile_baseline(tmp_path: Path) -> None:
    package, contract = _inputs(tmp_path)
    profile = tmp_path / "profile.json"
    document = _profile()
    budget = document["resource_budget"]
    assert isinstance(budget, dict)
    budget["max_source_bytes"] = 1
    profile.write_text(json.dumps(document))

    result = CliRunner().invoke(
        cli,
        [
            "validate",
            str(package),
            "-c",
            str(contract),
            "--execution-profile",
            str(profile),
            "--limit",
            f"max_source_bytes={len(package.read_bytes())}",
        ],
    )

    assert result.exit_code == 0


def test_profile_rejects_inconsistent_per_item_and_total_limits(tmp_path: Path) -> None:
    package, contract = _inputs(tmp_path)
    profile = tmp_path / "profile.json"
    document = _profile()
    budget = document["resource_budget"]
    assert isinstance(budget, dict)
    budget["max_features_per_layer"] = 1_000_001
    profile.write_text(json.dumps(document))

    result = CliRunner().invoke(
        cli, ["validate", str(package), "-c", str(contract), "--execution-profile", str(profile)]
    )

    assert result.exit_code == 64


def test_findings_destination_cannot_replace_execution_profile(tmp_path: Path) -> None:
    package, contract = _inputs(tmp_path)
    profile = tmp_path / "profile.json"
    source = json.dumps(_profile())
    profile.write_text(source)

    result = CliRunner().invoke(
        cli,
        [
            "validate",
            str(package),
            "-c",
            str(contract),
            "--execution-profile",
            str(profile),
            "--findings",
            str(profile),
            "--replace",
        ],
    )

    assert result.exit_code == 5
    assert profile.read_text() == source


def test_deeply_nested_profile_is_a_configuration_error(tmp_path: Path) -> None:
    profile = tmp_path / "profile.json"
    profile.write_text("[" * 100_000 + "0" + "]" * 100_000)

    result = CliRunner().invoke(
        cli,
        [
            "validate",
            str(tmp_path / "missing.gpkg"),
            "-c",
            str(tmp_path / "missing.yml"),
            "--execution-profile",
            str(profile),
        ],
    )

    assert result.exit_code == 64
    assert result.stderr_bytes == b"Execution Profile is invalid.\n"
