from __future__ import annotations

import json
from pathlib import Path
from typing import NoReturn

import pyogrio.raw
import pytest
from click.testing import CliRunner

from geolint_cli.main import click_cli
from geolint_core import (
    ExecutionControl,
    ResourceBudget,
    TechnicalFailure,
    validate_delivery_package,
)

ROOT = Path(__file__).parent / "conformance" / "v1"


@pytest.mark.parametrize(
    ("exception_type", "code"),
    [(MemoryError, "engine_resource_exhausted"), (ValueError, "engine_internal_error")],
)
def test_native_engine_fault_has_no_result_through_core_and_cli(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    exception_type: type[Exception],
    code: str,
) -> None:
    native_error = exception_type("secret at /private/native-path")

    def failed_read(*args: object, **kwargs: object) -> NoReturn:
        raise native_error

    monkeypatch.setattr(pyogrio.raw, "read", failed_read)
    package_path = ROOT / "packages" / "baseline.gpkg"
    contract_path = ROOT / "contracts" / "reference.yml"
    with pytest.raises(TechnicalFailure) as error:
        validate_delivery_package(
            package_path.read_bytes(),
            contract_path.read_bytes(),
            resource_budget=ResourceBudget.phase01_local_v1(),
            execution_control=ExecutionControl(10),
        )
    assert error.value.code == code
    assert error.value.__cause__ is native_error
    assert error.value.diagnostic is not None
    assert error.value.diagnostic.code == code
    assert error.value.diagnostic.details == {}
    assert "secret" not in error.value.message

    json_path = tmp_path / "result.json"
    findings_path = tmp_path / "findings.gpkg"
    cli = CliRunner().invoke(
        click_cli,
        [
            "validate",
            str(package_path),
            "--contract",
            str(contract_path),
            "--json",
            str(json_path),
            "--findings",
            str(findings_path),
            "--error-format",
            "json",
        ],
    )
    assert cli.exit_code == 2
    assert cli.stdout_bytes == b""
    diagnostic = json.loads(cli.stderr_bytes)
    assert diagnostic["kind"] == "technical_failure"
    assert diagnostic["code"] == code
    assert "verdict" not in diagnostic["details"]
    assert "secret" not in cli.stderr and "/private" not in cli.stderr
    assert not json_path.exists() and not findings_path.exists()


@pytest.mark.parametrize("exception_type", [KeyboardInterrupt, SystemExit])
def test_core_does_not_mask_process_control_exceptions(
    monkeypatch: pytest.MonkeyPatch, exception_type: type[BaseException]
) -> None:
    def failed_read(*args: object, **kwargs: object) -> NoReturn:
        raise exception_type()

    monkeypatch.setattr(pyogrio.raw, "read", failed_read)
    with pytest.raises(exception_type):
        validate_delivery_package(
            (ROOT / "packages" / "baseline.gpkg").read_bytes(),
            (ROOT / "contracts" / "reference.yml").read_bytes(),
            resource_budget=ResourceBudget.phase01_local_v1(),
            execution_control=ExecutionControl(10),
        )
