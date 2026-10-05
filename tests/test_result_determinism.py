from __future__ import annotations

import json
import platform
import sys
from dataclasses import fields, replace
from hashlib import sha256
from pathlib import Path

import numpy as np
import pyogrio
import pyproj
import shapely
from click.testing import CliRunner

from geolint_cli.main import click_cli as cli
from geolint_core import (
    ExecutionControl,
    LayerTarget,
    ResourceBudget,
    serialize_validation_result_json,
)
from support.contracts import contract, rule
from support.dataset_artifacts import Layer, geopackage
from support.validation import validate

_PRESENT = Layer("present", {"value": ["value"]})


def _contract() -> bytes:
    return contract(
        rule(
            "missing_layers",
            "required_layers",
            # Composed and decomposed é are distinct layer names.
            "{layers: [z, \u00e9, e\u0301, a]}",
            suggested_action="Add missing layers.",
        ),
        contract_id="deterministic-result",
    )


def test_public_result_has_closed_engine_compatibility_evidence(tmp_path: Path) -> None:
    package = geopackage(tmp_path / "package.gpkg", _PRESENT)
    contract_bytes = _contract()

    result = validate(package, contract_bytes)

    provenance = result.provenance
    manifest = provenance.compatibility_manifest
    assert provenance.delivery_package_sha256 == f"sha256:{sha256(package).hexdigest()}"
    assert provenance.validation_contract_sha256 == f"sha256:{sha256(contract_bytes).hexdigest()}"
    assert provenance.validation_contract_id == "deterministic-result"
    assert provenance.validation_contract_version == "1.0.0"
    assert provenance.engine_name == "geolint_core"
    expected_manifest = {
        "engine": {
            "name": "geolint_core",
            "version": provenance.engine_version,
            "build_content_sha256": provenance.engine_build_sha256,
        },
        "python": {
            "implementation": platform.python_implementation(),
            "version": platform.python_version(),
        },
        "native_stack": {
            "numpy": np.__version__,
            "pyogrio": pyogrio.__version__,
            "gdal": ".".join(map(str, pyogrio.__gdal_version__)),
            "shapely": shapely.__version__,
            "geos": shapely.geos_version_string,
            "pyproj": pyproj.__version__,
            "proj": pyproj.proj_version_str,
        },
        "platform": {
            "os_family": platform.system(),
            "machine": platform.machine(),
            "byte_order": sys.byteorder,
        },
    }
    assert manifest == expected_manifest
    assert provenance.engine_build_sha256.startswith("sha256:")
    assert len(provenance.engine_build_sha256) == len("sha256:") + 64
    manifest_bytes = json.dumps(
        expected_manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()
    assert provenance.compatibility_fingerprint == sha256(manifest_bytes).hexdigest()
    assert not {"path", "host", "deadline", "resource_budget", "timestamp"} & {
        field.name for field in fields(provenance)
    }


def test_public_result_is_equal_with_sufficient_budget_and_deadline_changes(
    tmp_path: Path,
) -> None:
    package = geopackage(tmp_path / "package.gpkg", _PRESENT)
    contract_bytes = _contract()
    budget = ResourceBudget.phase01_local_v1()

    first = validate(
        package,
        contract_bytes,
        resource_budget=budget,
        execution_control=ExecutionControl(max_elapsed_seconds=10),
    )
    second = validate(
        package,
        contract_bytes,
        resource_budget=replace(budget, max_findings=budget.max_findings + 1),
        execution_control=ExecutionControl(max_elapsed_seconds=30),
    )

    assert first == second
    assert serialize_validation_result_json(first) == serialize_validation_result_json(second)
    assert [(finding.finding_id, finding.target) for finding in first.findings] == [
        ("F000001", LayerTarget("a")),
        ("F000002", LayerTarget("é")),
        ("F000003", LayerTarget("z")),
        ("F000004", LayerTarget("é")),
    ]


def test_contract_byte_change_changes_provenance_even_with_same_identity(tmp_path: Path) -> None:
    package = geopackage(tmp_path / "package.gpkg", _PRESENT)
    contract_bytes = _contract()
    annotated_contract = contract_bytes + b"# editorial note\n"

    first = validate(package, contract_bytes)
    second = validate(package, annotated_contract)

    assert first.findings == second.findings
    assert first.provenance.validation_contract_id == second.provenance.validation_contract_id
    assert (
        first.provenance.validation_contract_sha256 != second.provenance.validation_contract_sha256
    )


def test_cli_repeats_exact_result_bytes(tmp_path: Path) -> None:
    package_path = tmp_path / "package.gpkg"
    contract_path = tmp_path / "contract.yml"
    geopackage(package_path, _PRESENT)
    contract_path.write_bytes(_contract())
    runner = CliRunner()

    first = runner.invoke(cli, ["validate", str(package_path), "-c", str(contract_path)])
    second = runner.invoke(cli, ["validate", str(package_path), "-c", str(contract_path)])

    assert first.exit_code == second.exit_code == 1
    assert first.stdout_bytes == second.stdout_bytes
    assert not first.stdout_bytes.endswith(b"\n")
