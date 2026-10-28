from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path

import pytest
from click.testing import CliRunner

import geolint_core
from geolint_cli.main import click_cli as cli
from geolint_core import load_validation_contract, validate_dataset_artifact
from support.contracts import contract, rule
from support.dataset_artifacts import Layer, geopackage
from support.validation import validate


def _layer(name: str) -> Layer:
    return Layer(name, {"value": ["value-0"]})


def _contract_bytes() -> bytes:
    return contract(
        rule(
            "lines_required",
            "required_layers",
            "{layers: [lines]}",
            suggested_action="Add the missing lines layer.",
        )
    )


def test_validate_emits_canonical_json_for_pass(tmp_path: Path) -> None:
    dataset_artifact_path = tmp_path / "dataset.gpkg"
    contract_path = tmp_path / "contract.yml"
    geopackage(dataset_artifact_path, _layer("lines"))
    contract_bytes = _contract_bytes()
    contract_path.write_bytes(contract_bytes)

    result = CliRunner().invoke(
        cli,
        ["validate", str(dataset_artifact_path), "-c", str(contract_path)],
    )
    dataset_artifact_bytes = dataset_artifact_path.read_bytes()
    provenance = validate(dataset_artifact_bytes, contract_bytes).provenance

    expected_document = {
        "findings": [],
        "provenance": {
            "compatibility_fingerprint": provenance.compatibility_fingerprint,
            "compatibility_manifest": json.loads(
                json.dumps(dict(provenance.compatibility_manifest), default=dict)
            ),
            "dataset_artifact_sha256": f"sha256:{sha256(dataset_artifact_bytes).hexdigest()}",
            "details": {
                "dataset_artifact_format": "geopackage",
                "geometry_crs": "EPSG:2180",
                "validation_contract_id": "phase01-reference",
                "validation_contract_schema_version": 1,
                "validation_contract_version": "1.0.0",
            },
            "engine_name": "geolint_core",
            "engine_version": geolint_core.__version__,
            "engine_build_sha256": provenance.engine_build_sha256,
            "validation_contract_sha256": f"sha256:{sha256(contract_bytes).hexdigest()}",
        },
        "result_schema_version": 2,
        "rule_outcomes": [
            {
                "finding_count": 0,
                "root_blocking_finding_ids": [],
                "rule_id": "lines_required",
                "status": "completed",
            }
        ],
        "summary": {
            "findings_blocking": 0,
            "findings_critical": 0,
            "findings_error": 0,
            "findings_info": 0,
            "findings_total": 0,
            "findings_warning": 0,
            "rules_completed": 1,
            "rules_declared": 1,
            "rules_not_evaluated": 0,
        },
        "verdict": "pass",
    }
    expected_bytes = json.dumps(
        expected_document,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode()

    assert result.exit_code == 0
    assert result.stdout_bytes == expected_bytes
    assert result.stderr_bytes == b""


def test_v_alias_emits_required_layers_fail(tmp_path: Path) -> None:
    dataset_artifact_path = tmp_path / "dataset.gpkg"
    contract_path = tmp_path / "contract.yml"
    geopackage(dataset_artifact_path, _layer("points"))
    contract_path.write_bytes(_contract_bytes())

    result = CliRunner().invoke(
        cli,
        ["v", str(dataset_artifact_path), "--contract", str(contract_path)],
    )

    document = json.loads(result.stdout_bytes)
    assert result.exit_code == 1
    assert document["verdict"] == "fail"
    assert document["summary"]["findings_blocking"] == 1
    assert document["rule_outcomes"] == [
        {
            "finding_count": 1,
            "root_blocking_finding_ids": [],
            "rule_id": "lines_required",
            "status": "completed",
        }
    ]
    assert document["findings"] == [
        {
            "details": {"layer": "lines"},
            "diagnostic_geometry": None,
            "finding_id": "F000001",
            "message": "Required layer 'lines' is missing.",
            "rule_id": "lines_required",
            "severity": "error",
            "suggested_action": "Add the missing lines layer.",
            "target": {"kind": "layer", "layer": "lines"},
        }
    ]
    assert (
        result.stdout_bytes
        == json.dumps(
            document,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    )
    assert not result.stdout_bytes.endswith(b"\n")
    assert result.stderr_bytes == b""


def test_validate_parses_and_plans_the_contract_exactly_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dataset_artifact_path = tmp_path / "dataset.gpkg"
    contract_path = tmp_path / "contract.yml"
    geopackage(dataset_artifact_path, _layer("lines"))
    contract_path.write_bytes(_contract_bytes())
    loaded: list[geolint_core.ValidationContract] = []
    validated: list[geolint_core.ValidationContract] = []

    def load(contract_bytes: bytes) -> geolint_core.ValidationContract:
        loaded.append(load_validation_contract(contract_bytes))
        return loaded[-1]

    def validate_against(
        dataset_artifact_bytes: bytes,
        validation_contract: geolint_core.ValidationContract,
        *,
        resource_budget: geolint_core.ResourceBudget,
        execution_control: geolint_core.ExecutionControl,
    ) -> geolint_core.ValidationResult:
        validated.append(validation_contract)
        return validate_dataset_artifact(
            dataset_artifact_bytes,
            validation_contract,
            resource_budget=resource_budget,
            execution_control=execution_control,
        )

    # Validation accepts only a checked contract and never parses or plans, so one public
    # load whose contract reaches validation proves the contract was read exactly once.
    monkeypatch.setattr(geolint_core, "load_validation_contract", load)
    monkeypatch.setattr(geolint_core, "validate_dataset_artifact", validate_against)

    result = CliRunner().invoke(
        cli, ["validate", str(dataset_artifact_path), "-c", str(contract_path)]
    )

    assert result.exit_code == 0, result.stderr
    assert len(loaded) == len(validated) == 1
    assert validated[0] is loaded[0]


def test_invalid_contract_is_distinct_from_a_completed_fail(tmp_path: Path) -> None:
    dataset_artifact_path = tmp_path / "dataset.gpkg"
    contract_path = tmp_path / "contract.yml"
    geopackage(dataset_artifact_path, _layer("lines"))
    contract_path.write_bytes(b"not: a validation contract\n")

    result = CliRunner().invoke(
        cli,
        ["validate", str(dataset_artifact_path), "-c", str(contract_path)],
    )

    assert result.exit_code == 3
    assert result.stdout_bytes == b""
    assert result.stderr_bytes == (
        b"Validation Contract is structurally or semantically invalid.\n"
    )


def test_unreadable_contract_uses_contract_exit_category(tmp_path: Path) -> None:
    dataset_artifact_path = tmp_path / "dataset.gpkg"
    geopackage(dataset_artifact_path, _layer("lines"))

    result = CliRunner().invoke(
        cli,
        ["validate", str(dataset_artifact_path), "-c", str(tmp_path / "missing.yml")],
    )

    assert result.exit_code == 3
    assert result.stdout_bytes == b""
    assert result.stderr_bytes == b"Validation Contract could not be read.\n"


def test_empty_contract_uses_contract_exit_category(tmp_path: Path) -> None:
    dataset_artifact_path = tmp_path / "dataset.gpkg"
    contract_path = tmp_path / "contract.yml"
    geopackage(dataset_artifact_path, _layer("lines"))
    contract_path.write_bytes(b"")

    result = CliRunner().invoke(
        cli,
        ["validate", str(dataset_artifact_path), "-c", str(contract_path)],
    )

    assert result.exit_code == 3
    assert result.stdout_bytes == b""
    assert result.stderr_bytes == b"Validation Contract is empty.\n"


def test_unreadable_dataset_artifact_uses_technical_exit_category(tmp_path: Path) -> None:
    contract_path = tmp_path / "contract.yml"
    contract_path.write_bytes(_contract_bytes())

    result = CliRunner().invoke(
        cli,
        ["validate", str(tmp_path / "missing.gpkg"), "-c", str(contract_path)],
    )

    assert result.exit_code == 2
    assert result.stdout_bytes == b""
    assert result.stderr_bytes == b"Dataset Artifact could not be read.\n"


def test_empty_dataset_artifact_uses_technical_exit_category(tmp_path: Path) -> None:
    dataset_artifact_path = tmp_path / "dataset.gpkg"
    contract_path = tmp_path / "contract.yml"
    dataset_artifact_path.write_bytes(b"")
    contract_path.write_bytes(_contract_bytes())

    result = CliRunner().invoke(
        cli,
        ["validate", str(dataset_artifact_path), "-c", str(contract_path)],
    )

    assert result.exit_code == 2
    assert result.stdout_bytes == b""
    assert result.stderr_bytes == b"Dataset Artifact is empty.\n"


def test_unsupported_dataset_artifact_format_produces_no_validation_result(tmp_path: Path) -> None:
    dataset_artifact_path = tmp_path / "dataset.bin"
    contract_path = tmp_path / "contract.yml"
    dataset_artifact_path.write_bytes(b"unsupported package content")
    contract_path.write_bytes(_contract_bytes())

    result = CliRunner().invoke(
        cli,
        ["validate", str(dataset_artifact_path), "-c", str(contract_path)],
    )

    assert result.exit_code == 4
    assert result.stdout_bytes == b""
    assert result.stderr_bytes == b"Dataset Artifact content is not a supported format.\n"


def test_missing_required_arguments_is_a_usage_error() -> None:
    result = CliRunner().invoke(cli, ["validate"])

    assert result.exit_code == 64
    assert result.stdout_bytes == b""
    assert b"Missing argument 'DATASET_ARTIFACT'." in result.stderr_bytes


def test_cli_exposes_transitive_root_blocking_outcomes(tmp_path: Path) -> None:
    dataset_artifact_path = tmp_path / "source.gpkg"
    contract_path = tmp_path / "contract.yml"
    geopackage(dataset_artifact_path, Layer("points", {"point_id": ["P-1"]}))
    contract_path.write_bytes(
        contract(
            *(
                rule(
                    "lines_line_id_type",
                    "field_types",
                    "{layer: lines, field: line_id, expected_type: string}",
                    suggested_action="Store line_id as text.",
                ),
                rule(
                    "lines_required_columns",
                    "required_columns",
                    "{layer: lines, columns: [line_id]}",
                    suggested_action="Add line_id.",
                ),
                rule(
                    "lines_required",
                    "required_layers",
                    "{layers: [lines]}",
                    suggested_action="Add lines.",
                ),
            )
        )
    )

    cli_result = CliRunner().invoke(
        cli,
        ["validate", str(dataset_artifact_path), "--contract", str(contract_path)],
    )

    document = json.loads(cli_result.stdout_bytes)
    assert cli_result.exit_code == 1
    assert [outcome["status"] for outcome in document["rule_outcomes"]] == [
        "not_evaluated",
        "not_evaluated",
        "completed",
    ]
    assert [outcome["root_blocking_finding_ids"] for outcome in document["rule_outcomes"]] == [
        ["F000001"],
        ["F000001"],
        [],
    ]
