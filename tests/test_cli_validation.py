from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path

import numpy as np
import pyogrio.raw
from click.testing import CliRunner

import geolint_core
from geolint_cli.main import click_cli as cli


def _write_geopackage(path: Path, *layer_names: str) -> None:
    for index, layer_name in enumerate(layer_names):
        pyogrio.raw.write(
            path,
            None,
            [np.asarray([f"value-{index}"], dtype=object)],
            ["value"],
            layer=layer_name,
            driver="GPKG",
            append=index > 0,
        )


def _contract_bytes() -> bytes:
    return b"""\
schema_version: 1
contract_id: phase01-reference
contract_version: 1.0.0
expected_crs: EPSG:2180
rules:
  - rule_id: lines_required
    type: required_layers
    severity: error
    suggested_action: Add the missing lines layer.
    config:
      layers: [lines]
"""


def test_validate_emits_canonical_json_for_pass(tmp_path: Path) -> None:
    delivery_path = tmp_path / "delivery.gpkg"
    contract_path = tmp_path / "contract.yml"
    _write_geopackage(delivery_path, "lines")
    contract_bytes = _contract_bytes()
    contract_path.write_bytes(contract_bytes)

    result = CliRunner().invoke(
        cli,
        ["validate", str(delivery_path), "-c", str(contract_path)],
    )
    provenance = geolint_core.validate_delivery_package(
        delivery_path.read_bytes(),
        contract_bytes,
        resource_budget=geolint_core.ResourceBudget.phase01_local_v1(),
        execution_control=geolint_core.ExecutionControl(max_elapsed_seconds=10),
    ).provenance

    expected_document = {
        "findings": [],
        "provenance": {
            "compatibility_fingerprint": provenance.compatibility_fingerprint,
            "compatibility_manifest": json.loads(
                json.dumps(dict(provenance.compatibility_manifest), default=dict)
            ),
            "delivery_package_sha256": f"sha256:{sha256(delivery_path.read_bytes()).hexdigest()}",
            "details": {
                "delivery_package_format": "geopackage",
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
        "result_schema_version": 1,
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
    delivery_path = tmp_path / "delivery.gpkg"
    contract_path = tmp_path / "contract.yml"
    _write_geopackage(delivery_path, "points")
    contract_path.write_bytes(_contract_bytes())

    result = CliRunner().invoke(
        cli,
        ["v", str(delivery_path), "--contract", str(contract_path)],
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


def test_invalid_contract_is_distinct_from_a_completed_fail(tmp_path: Path) -> None:
    delivery_path = tmp_path / "delivery.gpkg"
    contract_path = tmp_path / "contract.yml"
    _write_geopackage(delivery_path, "lines")
    contract_path.write_bytes(b"not: a validation contract\n")

    result = CliRunner().invoke(
        cli,
        ["validate", str(delivery_path), "-c", str(contract_path)],
    )

    assert result.exit_code == 3
    assert result.stdout_bytes == b""
    assert result.stderr_bytes == (
        b"Validation Contract is structurally or semantically invalid.\n"
    )


def test_unreadable_contract_uses_contract_exit_category(tmp_path: Path) -> None:
    delivery_path = tmp_path / "delivery.gpkg"
    _write_geopackage(delivery_path, "lines")

    result = CliRunner().invoke(
        cli,
        ["validate", str(delivery_path), "-c", str(tmp_path / "missing.yml")],
    )

    assert result.exit_code == 3
    assert result.stdout_bytes == b""
    assert result.stderr_bytes == b"Validation Contract could not be read.\n"


def test_empty_contract_uses_contract_exit_category(tmp_path: Path) -> None:
    delivery_path = tmp_path / "delivery.gpkg"
    contract_path = tmp_path / "contract.yml"
    _write_geopackage(delivery_path, "lines")
    contract_path.write_bytes(b"")

    result = CliRunner().invoke(
        cli,
        ["validate", str(delivery_path), "-c", str(contract_path)],
    )

    assert result.exit_code == 3
    assert result.stdout_bytes == b""
    assert result.stderr_bytes == b"Validation Contract is empty.\n"


def test_unreadable_delivery_package_uses_technical_exit_category(tmp_path: Path) -> None:
    contract_path = tmp_path / "contract.yml"
    contract_path.write_bytes(_contract_bytes())

    result = CliRunner().invoke(
        cli,
        ["validate", str(tmp_path / "missing.gpkg"), "-c", str(contract_path)],
    )

    assert result.exit_code == 2
    assert result.stdout_bytes == b""
    assert result.stderr_bytes == b"Delivery Package could not be read.\n"


def test_empty_delivery_package_uses_technical_exit_category(tmp_path: Path) -> None:
    delivery_path = tmp_path / "delivery.gpkg"
    contract_path = tmp_path / "contract.yml"
    delivery_path.write_bytes(b"")
    contract_path.write_bytes(_contract_bytes())

    result = CliRunner().invoke(
        cli,
        ["validate", str(delivery_path), "-c", str(contract_path)],
    )

    assert result.exit_code == 2
    assert result.stdout_bytes == b""
    assert result.stderr_bytes == b"Delivery Package is empty.\n"


def test_unsupported_package_format_produces_no_validation_result(tmp_path: Path) -> None:
    delivery_path = tmp_path / "delivery.bin"
    contract_path = tmp_path / "contract.yml"
    delivery_path.write_bytes(b"unsupported package content")
    contract_path.write_bytes(_contract_bytes())

    result = CliRunner().invoke(
        cli,
        ["validate", str(delivery_path), "-c", str(contract_path)],
    )

    assert result.exit_code == 4
    assert result.stdout_bytes == b""
    assert result.stderr_bytes == b"Delivery Package content is not a supported format.\n"


def test_missing_required_arguments_is_a_usage_error() -> None:
    result = CliRunner().invoke(cli, ["validate"])

    assert result.exit_code == 64
    assert result.stdout_bytes == b""
    assert b"Missing argument 'DELIVERY_PACKAGE'." in result.stderr_bytes
