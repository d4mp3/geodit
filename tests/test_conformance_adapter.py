from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from geolint_cli.main import click_cli
from geolint_core import (
    ExecutionControl,
    ResourceBudget,
    serialize_validation_result_json,
    validate_delivery_package,
)
from gpkg_inspector import inspect_findings

ROOT = Path(__file__).parent / "conformance" / "v1"
CASES: dict[str, Any] = {
    case["id"]: case for case in json.loads((ROOT / "cases.json").read_text())["cases"]
}
MATRIX: dict[str, Any] = json.loads((ROOT / "adapter_matrix.json").read_text())


def test_adapter_matrix_has_unique_scenarios_and_all_exit_policies() -> None:
    assert MATRIX["adapter_matrix_version"] == 1
    scenarios = MATRIX["scenarios"]
    assert len({scenario["id"] for scenario in scenarios}) == len(scenarios)
    assert set(MATRIX["exit_codes"]) == {"0", "1", "2", "3", "4", "5", "64", "130"}
    for scenario in scenarios:
        assert scenario["case"] in CASES
    for reference in MATRIX["exit_codes"].values():
        if reference in CASES:
            continue
        file_path, function = reference.split("::")
        assert f"def {function}(" in Path(file_path).read_text()


@pytest.mark.parametrize("scenario", MATRIX["scenarios"], ids=lambda scenario: scenario["id"])
def test_real_cli_adapter_matrix(scenario: dict[str, Any], tmp_path: Path) -> None:
    case = CASES[scenario["case"]]
    package = (ROOT / case["package"]["path"]).read_bytes()
    contract = (ROOT / case["contract"]["path"]).read_bytes()
    result = validate_delivery_package(
        package,
        contract,
        resource_budget=ResourceBudget.phase01_local_v1(),
        execution_control=ExecutionControl(10),
    )
    canonical = serialize_validation_result_json(result)

    transport = scenario["transport"]
    package_arg = str(ROOT / case["package"]["path"])
    stdin = None
    if transport == "stdin":
        package_arg = "-"
        stdin = package
    elif transport == "renamed":
        disguised = tmp_path / "delivery.gpkg"
        disguised.write_bytes(package)
        package_arg = str(disguised)

    options: list[str] = []
    json_path = tmp_path / "result.json"
    findings_path = tmp_path / "findings.gpkg"
    if scenario["output"] == "file":
        options.extend(("--json", str(json_path)))
    if scenario.get("findings"):
        options.extend(("--findings", str(findings_path)))
    if scenario.get("status"):
        options.extend(("--status", scenario["status"]))

    cli = CliRunner().invoke(
        click_cli,
        [
            scenario["command"],
            package_arg,
            "--contract",
            str(ROOT / case["contract"]["path"]),
            *options,
        ],
        input=stdin,
    )

    assert cli.exit_code == case["expected"]["exit_code"]
    if scenario["output"] == "file":
        assert cli.stdout_bytes == b""
        assert json_path.read_bytes() == canonical
    else:
        assert cli.stdout_bytes == canonical
    if scenario.get("findings"):
        expected = json.loads((ROOT / case["expected"]["findings"]).read_text())
        rows = inspect_findings(findings_path)["rows"]
        assert [row[1] for row in rows] == [row["finding_id"] for row in expected["rows"]]
    if scenario.get("status"):
        assert b"Verdict: PASS" in cli.stderr_bytes
        assert b"Complete Findings:" in cli.stderr_bytes
        assert len(cli.stderr_bytes) < 4096
    else:
        assert cli.stderr_bytes == b""
