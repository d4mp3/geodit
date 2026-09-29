from __future__ import annotations

import signal
from pathlib import Path
from typing import BinaryIO, Literal, cast

import click
import numpy as np
import pyogrio.raw
import pytest
from click.testing import CliRunner

from geolint_cli.main import click_cli as cli
from geolint_core import (
    ExecutionControl,
    InvalidValidationRequestError,
    ResourceBudget,
    TechnicalFailure,
    Verdict,
    validate_delivery_package,
)


class _CancellationSignal:
    def __init__(self, cancelled: bool = False) -> None:
        self.cancelled = cancelled

    def is_cancelled(self) -> bool:
        return self.cancelled


def _package_bytes(tmp_path: Path) -> bytes:
    path = tmp_path / "delivery.gpkg"
    pyogrio.raw.write(
        path,
        None,
        [np.asarray(["value"], dtype=object)],
        ["value"],
        layer="lines",
        driver="GPKG",
    )
    return path.read_bytes()


def _validate(package: bytes, contract: bytes, control: ExecutionControl) -> Verdict:
    return validate_delivery_package(
        package,
        contract,
        resource_budget=ResourceBudget.phase01_local_v1(),
        execution_control=control,
    ).verdict


@pytest.mark.parametrize("seconds", [0, -1, float("nan"), float("inf"), True])
def test_deadline_must_be_positive_and_finite(seconds: float) -> None:
    with pytest.raises(InvalidValidationRequestError) as error:
        ExecutionControl(max_elapsed_seconds=seconds)
    assert error.value.code == "invalid_execution_control"


def test_pre_cancelled_call_exposes_no_validation_result(
    tmp_path: Path, valid_contract_bytes: bytes
) -> None:
    with pytest.raises(TechnicalFailure) as error:
        _validate(
            _package_bytes(tmp_path),
            valid_contract_bytes,
            ExecutionControl(60, _CancellationSignal(cancelled=True)),
        )
    assert error.value.code == "validation_cancelled"


def test_deadline_precedes_simultaneous_cancellation(
    tmp_path: Path, valid_contract_bytes: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    times = iter((0.0, 1.0))
    monkeypatch.setattr("geolint_core._execution.monotonic", lambda: next(times))
    with pytest.raises(TechnicalFailure) as error:
        _validate(
            _package_bytes(tmp_path),
            valid_contract_bytes,
            ExecutionControl(1, _CancellationSignal(cancelled=True)),
        )
    assert error.value.code == "validation_deadline_exceeded"


def test_deadline_expiring_during_native_read_exposes_no_result(
    tmp_path: Path, valid_contract_bytes: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    package = _package_bytes(tmp_path)
    elapsed = 0.0
    monkeypatch.setattr("geolint_core._execution.monotonic", lambda: elapsed)
    original_read = pyogrio.raw.read

    def read_after_deadline(*args: object, **kwargs: object) -> object:
        nonlocal elapsed
        snapshot = original_read(*args, **kwargs)
        elapsed = 61.0
        return snapshot

    monkeypatch.setattr(pyogrio.raw, "read", read_after_deadline)
    with pytest.raises(TechnicalFailure) as error:
        _validate(package, valid_contract_bytes, ExecutionControl(60))
    assert error.value.code == "validation_deadline_exceeded"


def test_cancellation_observed_after_native_read_exposes_no_result(
    tmp_path: Path, valid_contract_bytes: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    package = _package_bytes(tmp_path)
    token = _CancellationSignal()
    original_read = pyogrio.raw.read

    def read_and_cancel(*args: object, **kwargs: object) -> object:
        snapshot = original_read(*args, **kwargs)
        token.cancelled = True
        return snapshot

    monkeypatch.setattr(pyogrio.raw, "read", read_and_cancel)
    with pytest.raises(TechnicalFailure) as error:
        _validate(package, valid_contract_bytes, ExecutionControl(60, token))
    assert error.value.code == "validation_cancelled"


def test_cancellation_after_completion_cannot_change_result(
    tmp_path: Path, valid_contract_bytes: bytes
) -> None:
    token = _CancellationSignal()
    package = _package_bytes(tmp_path)
    completed = _validate(package, valid_contract_bytes, ExecutionControl(60, token))
    token.cancelled = True
    assert completed is Verdict.PASS
    with pytest.raises(TechnicalFailure) as error:
        _validate(package, valid_contract_bytes, ExecutionControl(60, token))
    assert error.value.code == "validation_cancelled"


def test_cli_interrupt_exits_without_json(
    tmp_path: Path, valid_contract_bytes: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    package_path = tmp_path / "delivery.gpkg"
    contract_path = tmp_path / "contract.yml"
    package_path.write_bytes(_package_bytes(tmp_path))
    contract_path.write_bytes(valid_contract_bytes)
    original_get_stream = click.get_binary_stream

    def get_stream(name: Literal["stdin", "stdout", "stderr"]) -> BinaryIO:
        stream = original_get_stream(name)
        if name != "stdin":
            return stream

        class _InterruptingStream:
            def read(self, size: int = -1) -> bytes:
                signal.raise_signal(signal.SIGINT)
                return stream.read(size)

        return cast(BinaryIO, _InterruptingStream())

    monkeypatch.setattr(click, "get_binary_stream", get_stream)
    result = CliRunner().invoke(
        cli, ["validate", "-", "-c", str(contract_path)], input=package_path.read_bytes()
    )
    assert result.exit_code == 130
    assert result.stdout_bytes == b""
    assert result.stderr_bytes == b"Validation was cancelled.\n"


def test_cli_interrupt_after_completion_preserves_json(
    tmp_path: Path, valid_contract_bytes: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    package_path = tmp_path / "delivery.gpkg"
    contract_path = tmp_path / "contract.yml"
    package_path.write_bytes(_package_bytes(tmp_path))
    contract_path.write_bytes(valid_contract_bytes)
    original_get_stream = click.get_binary_stream

    def get_stream(name: Literal["stdin", "stdout", "stderr"]) -> BinaryIO:
        stream = original_get_stream(name)
        if name != "stdout":
            return stream

        class _LateInterruptStream:
            def write(self, content: bytes) -> int:
                signal.raise_signal(signal.SIGINT)
                return stream.write(content)

            def flush(self) -> None:
                stream.flush()

        return cast(BinaryIO, _LateInterruptStream())

    monkeypatch.setattr(click, "get_binary_stream", get_stream)
    result = CliRunner().invoke(cli, ["validate", str(package_path), "-c", str(contract_path)])
    assert result.exit_code == 0
    assert b'"verdict":"pass"' in result.stdout_bytes
    assert result.stderr_bytes == b""
