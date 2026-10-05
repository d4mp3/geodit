"""Every outcome of `geolint validate`, driven through the Click command with real inputs."""

from __future__ import annotations

import json
import os
import stat
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import IO, Any

import pytest
from click.testing import CliRunner

import geolint_core
from geolint_cli.main import click_cli
from geolint_core import TechnicalFailure
from support.interrupts import InterruptingStdin

CORPUS = Path(__file__).parent / "corpus" / "json_v1"
PACKAGES = Path(__file__).parent / "conformance" / "v1" / "packages"
POINT = str(CORPUS / "point.gpkg")
PASS_CONTRACT = str(CORPUS / "pass.yml")


def _diagnose(*arguments: str, input: IO[bytes] | None = None) -> tuple[int, bytes, dict[str, Any]]:
    result = CliRunner().invoke(click_cli, [*arguments, "--error-format", "json"], input=input)
    assert result.stderr_bytes.count(b"\n") == 1, result.stderr
    return result.exit_code, result.stdout_bytes, json.loads(result.stderr_bytes)


def _expected(
    exit_code: int,
    kind: str,
    code: str,
    message: str,
    suggested_action: str,
    details: dict[str, object] | None = None,
) -> dict[str, object]:
    return {
        "cli_error_schema_version": 1,
        "exit_code": exit_code,
        "kind": kind,
        "code": code,
        "message": message,
        "suggested_action": suggested_action,
        "details": details or {},
    }


@pytest.fixture
def read_only_directory(tmp_path: Path) -> Iterator[Path]:
    if sys.platform == "win32" or os.geteuid() == 0:
        pytest.skip("directory permissions do not stop this user from writing")
    directory = tmp_path / "read-only"
    directory.mkdir()
    directory.chmod(stat.S_IRUSR | stat.S_IXUSR)
    yield directory
    directory.chmod(stat.S_IRWXU)


@pytest.mark.parametrize(("case", "exit_code"), [("pass", 0), ("fail", 1)])
def test_a_completed_verdict_exits_with_its_code_and_no_diagnostic(
    case: str, exit_code: int
) -> None:
    result = CliRunner().invoke(
        click_cli, ["validate", POINT, "-c", str(CORPUS / f"{case}.yml"), "--error-format", "json"]
    )

    assert result.exit_code == exit_code
    assert result.stdout_bytes == (CORPUS / f"{case}.json").read_bytes()
    assert result.stderr_bytes == b""


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (b"", "Delivery Package is empty."),
        (None, "Delivery Package could not be read."),
    ],
)
def test_a_dataset_artifact_access_failure_exits_2(
    tmp_path: Path, source: bytes | None, message: str
) -> None:
    package = tmp_path / "package"
    if source is None:
        package.mkdir()
    else:
        package.write_bytes(source)

    exit_code, stdout, diagnostic = _diagnose("validate", str(package), "-c", PASS_CONTRACT)

    assert (exit_code, stdout) == (2, b"")
    assert diagnostic == _expected(
        2,
        "technical_failure",
        "delivery_package_access_failed",
        message,
        "Provide a readable Delivery Package.",
    )


@pytest.mark.parametrize(
    ("arguments", "code", "message", "details"),
    [
        (
            [str(PACKAGES / "malformed.gpkg")],
            "delivery_package_unreadable",
            "Delivery Package could not be read completely.",
            {"format": "geopackage"},
        ),
        (
            [POINT, "--limit", "max_source_bytes=1"],
            "validation_work_limit_exceeded",
            "Validation exceeds a configured resource limit.",
            {"limit": "max_source_bytes", "configured_value": 1},
        ),
    ],
    ids=["unreadable_input", "limit_exceeded"],
)
def test_a_technical_failure_that_stops_reading_exits_2(
    arguments: list[str], code: str, message: str, details: dict[str, object]
) -> None:
    exit_code, stdout, diagnostic = _diagnose("validate", *arguments, "-c", PASS_CONTRACT)

    assert (exit_code, stdout) == (2, b"")
    assert diagnostic == _expected(
        2,
        "technical_failure",
        code,
        message,
        "Inspect the Delivery Package and execution limits.",
        details,
    )


def test_an_engine_failure_exits_2(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        raise TechnicalFailure("validation_engine_failed", details={"operation": "planning"})

    monkeypatch.setattr(geolint_core, "validate_delivery_package", fail)

    exit_code, stdout, diagnostic = _diagnose("validate", POINT, "-c", PASS_CONTRACT)

    assert (exit_code, stdout) == (2, b"")
    assert diagnostic == _expected(
        2,
        "technical_failure",
        "validation_engine_failed",
        "Validation engine could not complete an operation.",
        "Inspect the Delivery Package and execution limits.",
        {"operation": "planning"},
    )


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (b"", "Validation Contract is empty."),
        (None, "Validation Contract could not be read."),
    ],
)
def test_a_contract_access_failure_exits_3(
    tmp_path: Path, source: bytes | None, message: str
) -> None:
    contract = tmp_path / "contract.yml"
    if source is not None:
        contract.write_bytes(source)

    exit_code, stdout, diagnostic = _diagnose("validate", POINT, "-c", str(contract))

    assert (exit_code, stdout) == (3, b"")
    assert diagnostic == _expected(
        3,
        "contract_access_failure",
        "contract_access_failed",
        message,
        "Provide a readable Validation Contract.",
    )


def test_a_contract_validation_failure_exits_3(tmp_path: Path) -> None:
    contract = tmp_path / "contract.yml"
    contract.write_bytes(b"[]\n")

    exit_code, stdout, diagnostic = _diagnose("validate", POINT, "-c", str(contract))

    assert (exit_code, stdout) == (3, b"")
    assert diagnostic["exit_code"] == 3
    assert diagnostic["kind"] == "contract_validation_failure"
    assert diagnostic["code"] == "contract_validation_failed"
    assert diagnostic["suggested_action"] == "Correct the Validation Contract."
    assert diagnostic["details"]["diagnostics"]


def test_an_unsupported_format_exits_4() -> None:
    exit_code, stdout, diagnostic = _diagnose(
        "validate", str(PACKAGES / "unsupported.bin"), "-c", PASS_CONTRACT
    )

    assert (exit_code, stdout) == (4, b"")
    assert diagnostic == _expected(
        4,
        "technical_failure",
        "unsupported_package_format",
        "Delivery Package content is not a supported format.",
        "Provide one GeoPackage or a ZIP archive containing Shapefiles.",
    )


def test_an_unsafe_destination_exits_5_before_validation(tmp_path: Path) -> None:
    destination = tmp_path / "result.json"
    destination.write_bytes(b"original")

    exit_code, stdout, diagnostic = _diagnose(
        "validate", POINT, "-c", PASS_CONTRACT, "--json", str(destination)
    )

    assert (exit_code, stdout) == (5, b"")
    assert diagnostic == _expected(
        5,
        "artifact_generation_failure",
        "invalid_artifact_destination",
        "An output destination is unsafe or could not be published.",
        "Choose a safe output destination.",
    )


def test_a_json_publication_failure_exits_5_with_nothing_committed(
    tmp_path: Path, read_only_directory: Path
) -> None:
    exit_code, stdout, diagnostic = _diagnose(
        "validate",
        POINT,
        "-c",
        str(CORPUS / "fail.yml"),
        "--json",
        str(read_only_directory / "result.json"),
        "--findings",
        str(tmp_path / "findings.gpkg"),
    )

    assert (exit_code, stdout) == (5, b"")
    assert diagnostic == _expected(
        5,
        "artifact_generation_failure",
        "validation_result_json_failed",
        "The canonical JSON could not be published.",
        "Choose a writable JSON destination.",
        {"verdict": "fail", "json_committed": False, "findings_committed": False},
    )
    assert not (tmp_path / "findings.gpkg").exists()


def test_a_findings_publication_failure_exits_5_with_the_json_committed(
    tmp_path: Path, read_only_directory: Path
) -> None:
    json_path = tmp_path / "result.json"

    exit_code, stdout, diagnostic = _diagnose(
        "validate",
        POINT,
        "-c",
        PASS_CONTRACT,
        "--json",
        str(json_path),
        "--findings",
        str(read_only_directory / "findings.gpkg"),
    )

    assert (exit_code, stdout) == (5, b"")
    assert diagnostic == _expected(
        5,
        "artifact_generation_failure",
        "findings_geopackage_failed",
        "The Findings GeoPackage could not be created.",
        "Choose a writable Findings GeoPackage destination.",
        {"verdict": "pass", "json_committed": True, "findings_committed": False},
    )
    assert json_path.read_bytes() == (CORPUS / "pass.json").read_bytes()


def test_a_usage_error_exits_64_as_plain_text() -> None:
    result = CliRunner().invoke(click_cli, ["validate", POINT, "--error-format", "json"])

    assert result.exit_code == 64
    assert result.stdout_bytes == b""
    assert b"Missing option '--contract'" in result.stderr_bytes


def test_an_execution_profile_error_exits_64(tmp_path: Path) -> None:
    profile = tmp_path / "profile.json"
    profile.write_bytes(b"{}")

    exit_code, stdout, diagnostic = _diagnose(
        "validate", POINT, "-c", PASS_CONTRACT, "--execution-profile", str(profile)
    )

    assert (exit_code, stdout) == (64, b"")
    assert diagnostic == _expected(
        64,
        "cli_configuration_error",
        "invalid_execution_profile",
        "Execution Profile is invalid.",
        "Correct the Execution Profile or overrides.",
    )


def test_an_interrupt_before_completion_exits_130() -> None:
    exit_code, stdout, diagnostic = _diagnose(
        "validate",
        "-",
        "-c",
        PASS_CONTRACT,
        input=InterruptingStdin((CORPUS / "point.gpkg").read_bytes()),
    )

    assert (exit_code, stdout) == (130, b"")
    assert diagnostic == _expected(
        130,
        "interrupted",
        "validation_cancelled",
        "Validation was cancelled.",
        "Inspect the Delivery Package and execution limits.",
    )


def test_an_unexpected_cli_error_exits_2_without_its_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("token=/private/secret")

    monkeypatch.setattr(geolint_core, "validate_delivery_package", fail)

    exit_code, stdout, diagnostic = _diagnose("validate", POINT, "-c", PASS_CONTRACT)

    assert (exit_code, stdout) == (2, b"")
    assert diagnostic == _expected(
        2,
        "cli_internal_error",
        "cli_internal_error",
        "The CLI could not complete validation.",
        "Retry the command or report the failure.",
    )
