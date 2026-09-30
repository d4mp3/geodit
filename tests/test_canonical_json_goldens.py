from __future__ import annotations

import json
import platform
from hashlib import sha256
from pathlib import Path

import pytest
from click.testing import CliRunner

from geolint_cli.main import click_cli as cli
from geolint_core import (
    ExecutionControl,
    ResourceBudget,
    RuleOutcomeStatus,
    Verdict,
    serialize_validation_result_json,
    validate_delivery_package,
)

CORPUS = Path(__file__).parent / "corpus" / "json_v1"


@pytest.mark.parametrize(
    ("case", "verdict", "exit_code", "finding_count", "not_evaluated"),
    [
        ("pass", Verdict.PASS, 0, 0, 0),
        ("nonblocking", Verdict.PASS, 0, 1, 0),
        ("fail", Verdict.FAIL, 1, 1, 0),
        ("not_evaluated", Verdict.FAIL, 1, 1, 2),
    ],
)
def test_canonical_json_goldens_through_public_core_and_real_cli(
    case: str,
    verdict: Verdict,
    exit_code: int,
    finding_count: int,
    not_evaluated: int,
    pytestconfig: pytest.Config,
) -> None:
    manifest = json.loads((CORPUS / "manifest.json").read_text())
    package_path = CORPUS / "point.gpkg"
    contract_path = CORPUS / f"{case}.yml"
    package = package_path.read_bytes()
    contract = contract_path.read_bytes()
    case_metadata = manifest["cases"][case]

    assert manifest["corpus_version"] == 1
    assert manifest["canonical_json_profile"] == "RFC 8785"
    assert f"sha256:{sha256(package).hexdigest()}" == manifest["delivery_package_sha256"]
    assert f"sha256:{sha256(contract).hexdigest()}" == case_metadata["contract_sha256"]

    result = validate_delivery_package(
        package,
        contract,
        resource_budget=ResourceBudget.phase01_local_v1(),
        execution_control=ExecutionControl(max_elapsed_seconds=10),
    )
    canonical_bytes = serialize_validation_result_json(result)
    cli_result = CliRunner().invoke(
        cli,
        ["validate", str(package_path), "--contract", str(contract_path)],
    )

    assert result.verdict is verdict
    assert len(result.findings) == finding_count
    assert (
        sum(outcome.status is RuleOutcomeStatus.NOT_EVALUATED for outcome in result.rule_outcomes)
        == not_evaluated
    )
    assert result.result_schema_version == manifest["result_schema_version"]
    assert cli_result.exit_code == exit_code
    assert cli_result.stdout_bytes == canonical_bytes
    assert cli_result.stderr_bytes == b""
    assert canonical_bytes == serialize_validation_result_json(result)
    assert not canonical_bytes.endswith(b"\n")

    actual_manifest = result.provenance.compatibility_manifest
    certified_manifest = manifest["certified_manifest"]
    if pytestconfig.getoption("--require-linux-certification") or (
        all(
            actual_manifest[section] == certified_manifest[section]
            for section in ("python", "native_stack", "platform")
        )
        and result.provenance.engine_version == certified_manifest["engine"]["version"]
    ):
        assert (
            result.provenance.compatibility_fingerprint
            == manifest["certified_compatibility_fingerprint"]
        )
        assert platform.system() == "Linux" and platform.machine() == "x86_64"
        assert actual_manifest == certified_manifest
        assert f"sha256:{sha256(canonical_bytes).hexdigest()}" == case_metadata["result_sha256"]
        assert canonical_bytes == (CORPUS / f"{case}.json").read_bytes()
