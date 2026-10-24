from __future__ import annotations

import json
from pathlib import Path
from shutil import copyfile, copytree
from subprocess import run
from sys import executable
from typing import NoReturn

import pyogrio.raw
import pytest

import stress_runner


@pytest.mark.ci_only
def test_compact_stress_command_emits_blocking_evidence_and_informational_measurements(
    tmp_path: Path,
) -> None:
    report = tmp_path / "evidence.json"
    completed = run(
        [executable, "tests/stress_runner.py", "--tier", "compact", "--output", str(report)],
        capture_output=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr.decode()
    document = json.loads(report.read_bytes())
    assert document["schema_version"] == 1
    assert document["logical_checks"] == "passed"
    assert document["measurements_policy"] == "informational_no_sla"
    assert document["profile_matches_reference"] is True
    assert document["reference_environment"]["logical_cpu_count"] == 4
    assert document["reference_environment"]["memory_bytes"] == 8_589_934_592
    assert document["native_stack_drift"] is not None
    assert len(document["cases"]) == 14
    for case in document["cases"]:
        assert case["checks"] == ["below", "at", "above", "sufficient_budget_invariance"]
        assert case["status"] == "passed"
        assert case["elapsed_seconds"] > 0
        assert case["peak_rss_bytes"] is None or case["peak_rss_bytes"] > 0


@pytest.mark.slow
@pytest.mark.parametrize("mismatch", ["budget", "deadline"])
def test_stress_command_blocks_an_immutable_profile_mismatch(
    tmp_path: Path,
    mismatch: str,
) -> None:
    for name in ("stress_runner.py", "stress_cases.py"):
        copyfile(Path("tests") / name, tmp_path / name)
    copytree(Path("tests/support"), tmp_path / "support")
    reference = json.loads(Path("tests/stress_reference.json").read_bytes())
    if mismatch == "budget":
        reference["resource_budget"]["max_layers"] = 33
    else:
        reference["max_elapsed_seconds"] = 601
    (tmp_path / "stress_reference.json").write_text(json.dumps(reference))
    for relative in ("packages/baseline.gpkg", "contracts/reference.yml"):
        target = tmp_path / "conformance" / "v1" / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        copyfile(Path("tests/conformance/v1") / relative, target)
    report = tmp_path / "mismatch.json"

    completed = run(
        [
            executable,
            str(tmp_path / "stress_runner.py"),
            "--tier",
            "compact",
            "--case",
            "max_layers",
            "--output",
            str(report),
        ],
        capture_output=True,
        check=False,
    )

    assert completed.returncode == 1, completed.stderr.decode()
    document = json.loads(report.read_bytes())
    assert document["profile_matches_reference"] is False
    assert document["logical_checks"] == "failed"
    assert document["cases"][0]["status"] == "passed"


def test_baseline_native_failure_preserves_a_failed_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    report = tmp_path / "native-failure.json"

    def failed_read(*args: object, **kwargs: object) -> NoReturn:
        raise MemoryError("Native read failed")

    monkeypatch.setattr(pyogrio.raw, "read", failed_read)
    monkeypatch.setattr(
        "sys.argv", ["stress_runner.py", "--tier", "compact", "--output", str(report)]
    )

    assert stress_runner.main() == 1
    document = json.loads(report.read_bytes())
    assert document["logical_checks"] == "failed"
    assert document["environment_error"]["code"] == "engine_resource_exhausted"
    assert document["reference_environment"]["logical_cpu_count"] == 4
    assert document["environment"]["logical_cpu_count"] is not None
    assert document["measurements_policy"] == "informational_no_sla"
