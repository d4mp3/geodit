from __future__ import annotations

import json
import signal
from itertools import chain, repeat
from pathlib import Path
from typing import BinaryIO, Literal, cast

import click
import pyogrio.raw
import pytest
from click.testing import CliRunner
from shapely.geometry import LineString, Point

from geolint_cli.main import click_cli as cli
from geolint_core import (
    ExecutionControl,
    InvalidValidationRequestError,
    TechnicalFailure,
    Verdict,
)
from geolint_core._dataset import build_dataset, build_geometry_column, build_layer
from support.contracts import contract, rule
from support.dataset_artifacts import Layer, geopackage
from support.interrupts import InterruptingStdin
from support.validation import evaluate, validate
from support.workloads import limit_facts, over_limit


class _CancellationSignal:
    def __init__(self, cancelled: bool = False) -> None:
        self.cancelled = cancelled

    def is_cancelled(self) -> bool:
        return self.cancelled


class _CancelledAtCheck:
    """Reports cancellation from its given check on, or never, counting every check."""

    def __init__(self, check: int | None) -> None:
        self._check = check
        self.checks = 0

    def is_cancelled(self) -> bool:
        self.checks += 1
        return self._check is not None and self.checks >= self._check


_LINES = Layer("lines", {"value": ["value"]})


@pytest.mark.parametrize("seconds", [0, -1, float("nan"), float("inf"), True])
def test_deadline_must_be_positive_and_finite(seconds: float) -> None:
    with pytest.raises(InvalidValidationRequestError) as error:
        ExecutionControl(max_elapsed_seconds=seconds)
    assert error.value.code == "invalid_execution_control"


def test_pre_cancelled_call_exposes_no_validation_result(
    tmp_path: Path, valid_contract_bytes: bytes
) -> None:
    with pytest.raises(TechnicalFailure) as error:
        validate(
            geopackage(tmp_path / "delivery.gpkg", _LINES),
            valid_contract_bytes,
            execution_control=ExecutionControl(60, _CancellationSignal(cancelled=True)),
        )
    assert (error.value.code, error.value.category, error.value.details) == (
        "validation_cancelled",
        "cancelled",
        {},
    )


def test_deadline_precedes_simultaneous_cancellation(
    tmp_path: Path, valid_contract_bytes: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    times = iter((0.0, 1.0))
    monkeypatch.setattr("geolint_core._metering._clock", lambda: next(times))
    with pytest.raises(TechnicalFailure) as error:
        validate(
            geopackage(tmp_path / "delivery.gpkg", _LINES),
            valid_contract_bytes,
            execution_control=ExecutionControl(1, _CancellationSignal(cancelled=True)),
        )
    assert error.value.code == "validation_deadline_exceeded"


def _every_check_after_start_reads(elapsed: float, monkeypatch: pytest.MonkeyPatch) -> None:
    times = chain([0.0], repeat(elapsed))
    monkeypatch.setattr("geolint_core._metering._clock", lambda: next(times))


def test_a_run_just_before_its_deadline_completes(
    tmp_path: Path, valid_contract_bytes: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    _every_check_after_start_reads(59.999, monkeypatch)
    dataset_artifact = geopackage(tmp_path / "dataset.gpkg", _LINES)

    result = validate(
        dataset_artifact, valid_contract_bytes, execution_control=ExecutionControl(60)
    )

    assert result.verdict is Verdict.PASS


def test_a_run_that_reaches_its_deadline_exceeds_it(
    tmp_path: Path, valid_contract_bytes: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Unlike a Resource Budget limit, which accepts equality, reaching the deadline exceeds it.
    _every_check_after_start_reads(60.0, monkeypatch)
    dataset_artifact = geopackage(tmp_path / "dataset.gpkg", _LINES)

    with pytest.raises(TechnicalFailure) as error:
        validate(dataset_artifact, valid_contract_bytes, execution_control=ExecutionControl(60))

    assert limit_facts(error.value) == over_limit("max_elapsed_seconds", 60)


def test_every_interruption_check_of_rule_evaluation_observes_cancellation() -> None:
    lines = build_geometry_column([LineString([(0, 0), (10, 0)])] * 3, crs="EPSG:2180")
    targets = build_geometry_column([Point(0, 6), Point(0, -6)], crs="EPSG:2180")
    dataset = build_dataset(
        build_layer("lines", geometry=lines), build_layer("targets", geometry=targets)
    )
    contract_bytes = contract(
        rule("layers_required", "required_layers", "{layers: [lines, targets]}"),
        *(
            rule(f"{layer}_{rule_type}", rule_type, f"{{layer: {layer}}}")
            for layer in ("lines", "targets")
            for rule_type in ("crs_present", "crs_matches", "geometry_not_empty", "geometry_valid")
        ),
        rule(
            "near",
            "endpoint_near_feature",
            "{line_layer: lines, target_layer: targets, max_distance_m: 5}",
        ),
    )
    uncancelled = _CancelledAtCheck(None)
    evaluate(dataset, contract_bytes, execution_control=ExecutionControl(60, uncancelled))

    # An in-memory Dataset is not read, so every check is made while Rules are evaluated.
    assert uncancelled.checks > 1
    for check in range(1, uncancelled.checks + 1):
        with pytest.raises(TechnicalFailure) as error:
            evaluate(
                dataset,
                contract_bytes,
                execution_control=ExecutionControl(60, _CancelledAtCheck(check)),
            )
        assert error.value.code == "validation_cancelled"


def test_deadline_expiring_during_native_read_exposes_no_result(
    tmp_path: Path, valid_contract_bytes: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    package = geopackage(tmp_path / "delivery.gpkg", _LINES)
    elapsed = 0.0
    monkeypatch.setattr("geolint_core._metering._clock", lambda: elapsed)
    original_read = pyogrio.raw.read

    def read_after_deadline(*args: object, **kwargs: object) -> object:
        nonlocal elapsed
        snapshot = original_read(*args, **kwargs)
        elapsed = 61.0
        return snapshot

    monkeypatch.setattr(pyogrio.raw, "read", read_after_deadline)
    with pytest.raises(TechnicalFailure) as error:
        validate(package, valid_contract_bytes, execution_control=ExecutionControl(60))
    assert limit_facts(error.value) == over_limit("max_elapsed_seconds", 60)


def test_cancellation_observed_after_native_read_exposes_no_result(
    tmp_path: Path, valid_contract_bytes: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    package = geopackage(tmp_path / "delivery.gpkg", _LINES)
    token = _CancellationSignal()
    original_read = pyogrio.raw.read

    def read_and_cancel(*args: object, **kwargs: object) -> object:
        snapshot = original_read(*args, **kwargs)
        token.cancelled = True
        return snapshot

    monkeypatch.setattr(pyogrio.raw, "read", read_and_cancel)
    with pytest.raises(TechnicalFailure) as error:
        validate(package, valid_contract_bytes, execution_control=ExecutionControl(60, token))
    assert error.value.code == "validation_cancelled"


def test_cancellation_after_completion_cannot_change_result(
    tmp_path: Path, valid_contract_bytes: bytes
) -> None:
    token = _CancellationSignal()
    package = geopackage(tmp_path / "delivery.gpkg", _LINES)
    completed = validate(
        package, valid_contract_bytes, execution_control=ExecutionControl(60, token)
    ).verdict
    token.cancelled = True
    assert completed is Verdict.PASS
    with pytest.raises(TechnicalFailure) as error:
        validate(package, valid_contract_bytes, execution_control=ExecutionControl(60, token))
    assert error.value.code == "validation_cancelled"


def test_cli_interrupt_exits_without_json(tmp_path: Path, valid_contract_bytes: bytes) -> None:
    package_path = tmp_path / "delivery.gpkg"
    contract_path = tmp_path / "contract.yml"
    geopackage(package_path, _LINES)
    contract_path.write_bytes(valid_contract_bytes)
    result = CliRunner().invoke(
        cli,
        ["validate", "-", "-c", str(contract_path)],
        input=InterruptingStdin(package_path.read_bytes()),
    )
    assert result.exit_code == 130
    assert result.stdout_bytes == b""
    assert result.stderr_bytes == b"Validation was cancelled.\n"


def test_cli_reports_an_exceeded_deadline_with_its_configured_value(
    tmp_path: Path, valid_contract_bytes: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    dataset_artifact_path = tmp_path / "dataset.gpkg"
    contract_path = tmp_path / "contract.yml"
    geopackage(dataset_artifact_path, _LINES)
    contract_path.write_bytes(valid_contract_bytes)
    _every_check_after_start_reads(30.0, monkeypatch)

    result = CliRunner().invoke(
        cli,
        [
            *("validate", str(dataset_artifact_path), "-c", str(contract_path)),
            *("--max-elapsed-seconds", "30", "--error-format", "json"),
        ],
    )

    assert result.exit_code == 2
    assert result.stdout_bytes == b""
    diagnostic = json.loads(result.stderr_bytes)
    assert (diagnostic["kind"], diagnostic["code"], diagnostic["category"]) == (
        "technical_failure",
        "validation_deadline_exceeded",
        "limit_exceeded",
    )
    assert diagnostic["details"] == {"limit": "max_elapsed_seconds", "configured_value": 30}


def test_cli_interrupt_after_completion_preserves_json(
    tmp_path: Path, valid_contract_bytes: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    package_path = tmp_path / "delivery.gpkg"
    contract_path = tmp_path / "contract.yml"
    geopackage(package_path, _LINES)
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
