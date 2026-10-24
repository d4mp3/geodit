from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from subprocess import run
from sys import executable

import pytest

ROOT = Path(__file__).parent

pytestmark = pytest.mark.ci_only


@pytest.mark.parametrize("drift", ["manifest", "canonical_fingerprint", "conformance_fingerprint"])
def test_certification_rejects_drift_and_retains_observed_evidence(
    drift: str, tmp_path: Path
) -> None:
    source = ROOT / (
        "conformance/v1/cases.json"
        if drift == "conformance_fingerprint"
        else "corpus/json_v1/manifest.json"
    )
    original = source.read_bytes()
    certification = json.loads(original)
    if drift == "manifest":
        certification["certified_manifest"]["native_stack"]["gdal"] = "unreviewed"
    elif drift == "canonical_fingerprint":
        certification["certified_compatibility_fingerprint"] = "0" * 64
    else:
        certification["certified_fingerprint"] = "0" * 64
    changed = tmp_path / "certification.json"
    changed.write_text(json.dumps(certification), encoding="utf-8")
    report = tmp_path / "report.json"
    completed = run(
        [
            executable,
            str(ROOT / "check_linux_certification.py"),
            "--conformance" if drift == "conformance_fingerprint" else "--certification",
            str(changed),
            "--report",
            str(report),
        ],
        capture_output=True,
        check=False,
        timeout=30,
    )
    assert completed.returncode == 1
    diagnostic = {
        "manifest": b"manifest differs",
        "canonical_fingerprint": b"fingerprint differs from the canonical JSON",
        "conformance_fingerprint": b"fingerprint differs from the normative corpus",
    }[drift]
    assert diagnostic in completed.stderr
    assert b"reviewed recertification" in completed.stderr
    evidence = json.loads(report.read_text(encoding="utf-8"))
    assert evidence["status"] == "failed"
    if drift == "manifest":
        assert evidence["expected_manifest"]["native_stack"]["gdal"] == "unreviewed"
        assert evidence["observed_manifest"]["native_stack"]["gdal"] != "unreviewed"
    else:
        key = (
            "conformance_fingerprint"
            if drift == "conformance_fingerprint"
            else "expected_fingerprint"
        )
        assert evidence[key] == "0" * 64
        assert evidence["observed_fingerprint"] != evidence[key]
    assert len(evidence["observed_fingerprint"]) == 64
    assert source.read_bytes() == original


def test_required_certification_cannot_fall_back_to_semantic_goldens(tmp_path: Path) -> None:
    shutil.copytree(ROOT / "corpus/json_v1", tmp_path / "corpus/json_v1")
    for source in ("conftest.py", "test_canonical_json_goldens.py"):
        shutil.copyfile(ROOT / source, tmp_path / source)
    shutil.copytree(ROOT / "support", tmp_path / "support")
    manifest_path = tmp_path / "corpus/json_v1/manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["certified_manifest"]["native_stack"]["gdal"] = "unreviewed"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    command = [
        executable,
        "-m",
        "pytest",
        "-q",
        "-c",
        str(ROOT.parent / "pyproject.toml"),
        "--confcutdir",
        str(tmp_path),
        str(tmp_path / "test_canonical_json_goldens.py"),
    ]
    semantic = run(
        command,
        capture_output=True,
        check=False,
        timeout=30,
        env={**os.environ, "PYTEST_ADDOPTS": ""},
    )
    assert semantic.returncode == 0, semantic.stdout + semantic.stderr
    certified = run(
        [*command, "--require-linux-certification"],
        capture_output=True,
        check=False,
        timeout=30,
        env={**os.environ, "PYTEST_ADDOPTS": ""},
    )
    assert certified.returncode == 1, certified.stdout + certified.stderr
    assert b"4 failed" in certified.stdout
