from __future__ import annotations

import os
from pathlib import Path
from typing import BinaryIO, Literal, cast

import pytest
from click.testing import CliRunner

from geolint_cli.main import click_cli as cli
from gpkg_inspector import inspect_findings

CORPUS = Path(__file__).parent / "corpus" / "json_v1"


def _invoke(case: str, *options: str) -> tuple[int, bytes, bytes]:
    result = CliRunner().invoke(
        cli,
        [
            "validate",
            str(CORPUS / "point.gpkg"),
            "--contract",
            str(CORPUS / f"{case}.yml"),
            *options,
        ],
    )
    return result.exit_code, result.stdout_bytes, result.stderr_bytes


@pytest.mark.parametrize("case,exit_code", [("pass", 0), ("fail", 1)])
def test_json_file_receives_exact_canonical_bytes_and_leaves_stdout_empty(
    tmp_path: Path, case: str, exit_code: int
) -> None:
    destination = tmp_path / "result.json"

    status, stdout, stderr = _invoke(case, "--json", str(destination))

    assert status == exit_code
    assert stdout == stderr == b""
    assert destination.read_bytes() == (CORPUS / f"{case}.json").read_bytes()
    assert sorted(path.name for path in tmp_path.iterdir()) == ["result.json"]


def test_existing_json_requires_replace_and_is_replaced_atomically(tmp_path: Path) -> None:
    destination = tmp_path / "result.json"
    destination.write_bytes(b"original")

    status, stdout, _ = _invoke("pass", "--json", str(destination))
    assert status == 5
    assert stdout == b""
    assert destination.read_bytes() == b"original"

    status, stdout, stderr = _invoke("pass", "--json", str(destination), "--replace")
    assert status == 0
    assert stdout == stderr == b""
    assert destination.read_bytes() == (CORPUS / "pass.json").read_bytes()
    assert sorted(path.name for path in tmp_path.iterdir()) == ["result.json"]


def test_explicit_stdout_and_both_file_artifacts(tmp_path: Path) -> None:
    stdout_status, stdout, _ = _invoke("pass", "--json", "-")
    assert stdout_status == 0
    assert stdout == (CORPUS / "pass.json").read_bytes()

    json_path = tmp_path / "result.json"
    findings_path = tmp_path / "findings.gpkg"
    status, stdout, stderr = _invoke(
        "fail", "--json", str(json_path), "--findings", str(findings_path)
    )
    assert status == 1
    assert stdout == stderr == b""
    assert json_path.read_bytes() == (CORPUS / "fail.json").read_bytes()
    assert inspect_findings(findings_path)["rows"]
    assert sorted(path.name for path in tmp_path.iterdir()) == ["findings.gpkg", "result.json"]


@pytest.mark.parametrize("output", ["json", "findings"])
def test_output_must_not_alias_inputs_even_with_replace(tmp_path: Path, output: str) -> None:
    contract = tmp_path / "contract.yml"
    original = (CORPUS / "pass.yml").read_bytes()
    contract.write_bytes(original)
    alias = tmp_path / "alias"
    os.link(contract, alias)

    result = CliRunner().invoke(
        cli,
        [
            "validate",
            str(CORPUS / "point.gpkg"),
            "--contract",
            str(contract),
            f"--{output}",
            str(alias),
            "--replace",
        ],
    )

    assert result.exit_code == 5
    assert result.stdout_bytes == b""
    assert contract.read_bytes() == alias.read_bytes() == original


def test_outputs_must_be_distinct_before_contract_is_read(tmp_path: Path) -> None:
    destination = tmp_path / "same"
    result = CliRunner().invoke(
        cli,
        [
            "validate",
            str(CORPUS / "point.gpkg"),
            "--contract",
            str(tmp_path / "missing.yml"),
            "--json",
            str(destination),
            "--findings",
            str(destination),
        ],
    )

    assert result.exit_code == 5
    assert result.stdout_bytes == b""
    assert not destination.exists()


@pytest.mark.parametrize("kind", ["directory", "symlink", "missing_parent", "fifo"])
def test_unsafe_json_destination_is_rejected_before_validation(tmp_path: Path, kind: str) -> None:
    destination = tmp_path / "result.json"
    if kind == "directory":
        destination.mkdir()
    elif kind == "symlink":
        try:
            destination.symlink_to(tmp_path / "absent")
        except OSError:
            pytest.skip("symlinks are unavailable")
    elif kind == "missing_parent":
        destination = tmp_path / "absent" / "result.json"
    else:
        if not hasattr(os, "mkfifo"):
            pytest.skip("FIFOs are unavailable")
        os.mkfifo(destination)

    status, stdout, _ = _invoke("pass", "--json", str(destination), "--replace")

    assert status == 5
    assert stdout == b""


def test_findings_failure_preserves_published_json_and_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from geolint_core import ArtifactGenerationError

    def fail_findings(*_args: object, **_kwargs: object) -> None:
        raise ArtifactGenerationError(
            "findings_geopackage_failed",
            "The Findings GeoPackage could not be created.",
            artifact_kind="findings_geopackage",
        )

    monkeypatch.setattr("geolint_cli.main.write_findings_geopackage", fail_findings)
    destination = tmp_path / "result.json"
    status, stdout, stderr = _invoke(
        "fail", "--json", str(destination), "--findings", str(tmp_path / "findings.gpkg")
    )

    assert status == 5
    assert stdout == b""
    assert b"The Findings GeoPackage could not be created." in stderr
    assert b"Completed Verdict: FAIL" in stderr
    assert destination.read_bytes() == (CORPUS / "fail.json").read_bytes()
    assert sorted(path.name for path in tmp_path.iterdir()) == ["result.json"]


def test_json_install_failure_preserves_existing_file_and_cleans_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destination = tmp_path / "result.json"
    destination.write_bytes(b"original")

    def deny_replace(_source: Path, _destination: Path) -> None:
        raise OSError("injected failure")

    monkeypatch.setattr("geolint_cli._artifacts.os.replace", deny_replace)
    status, stdout, stderr = _invoke(
        "fail",
        "--json",
        str(destination),
        "--findings",
        str(tmp_path / "findings.gpkg"),
        "--replace",
    )

    assert status == 5
    assert stdout == b""
    assert b"Completed Verdict: FAIL" in stderr
    assert destination.read_bytes() == b"original"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["result.json"]


def test_nonregular_findings_destination_is_never_replaced(tmp_path: Path) -> None:
    if not hasattr(os, "mkfifo"):
        pytest.skip("FIFOs are unavailable")
    destination = tmp_path / "findings.gpkg"
    os.mkfifo(destination)

    status, stdout, _ = _invoke("pass", "--findings", str(destination), "--replace")

    assert status == 5
    assert stdout == b""
    assert destination.is_fifo()


def test_broken_json_stdout_pipe_reports_artifact_failure_and_verdict(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import click

    class BrokenStream:
        def write(self, _data: bytes) -> int:
            raise BrokenPipeError("closed pipe")

        def flush(self) -> None:
            raise BrokenPipeError("closed pipe")

    original_stream = click.get_binary_stream

    def stream(name: Literal["stdin", "stdout", "stderr"]) -> BinaryIO:
        if name == "stdout":
            return cast(BinaryIO, BrokenStream())
        return original_stream(name)

    monkeypatch.setattr("geolint_cli.main.click.get_binary_stream", stream)
    status, stdout, stderr = _invoke("fail")

    assert status == 5
    assert stdout == b""
    assert b"The canonical JSON could not be published." in stderr
    assert b"Completed Verdict: FAIL" in stderr
