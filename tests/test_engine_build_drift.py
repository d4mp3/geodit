from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from subprocess import CompletedProcess, run
from sys import executable
from typing import Any

import pytest

ROOT = Path(__file__).parent
CHECKER = ROOT / "check_linux_certification.py"

pytestmark = pytest.mark.ci_only


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    # A comment-only edit is the smallest real source change: it moves only the build hash.
    shutil.copytree(
        ROOT.parent / "src", tmp_path / "src", ignore=shutil.ignore_patterns("__pycache__")
    )
    with (tmp_path / "src/geodit_core/__init__.py").open("a", encoding="utf-8") as source:
        source.write("# Build-identity-only probe.\n")
    shutil.copytree(ROOT / "corpus", tmp_path / "corpus")
    shutil.copytree(
        ROOT / "conformance/v1",
        tmp_path / "conformance/v1",
        ignore=shutil.ignore_patterns("generators"),
    )
    return tmp_path


def _run_checker(
    workspace: Path, *options: str, pythonpath: tuple[Path, ...] = ()
) -> CompletedProcess[bytes]:
    return run(
        [
            executable,
            str(CHECKER),
            "--certification",
            str(workspace / "corpus/json_v1/manifest.json"),
            "--conformance",
            str(workspace / "conformance/v1/cases.json"),
            "--report",
            str(workspace / "report.json"),
            *options,
        ],
        capture_output=True,
        check=False,
        timeout=120,
        env={
            **os.environ,
            "PYTHONPATH": os.pathsep.join(map(str, (*pythonpath, workspace / "src"))),
        },
    )


def _goldens(workspace: Path) -> dict[str, bytes]:
    return {
        path.relative_to(workspace).as_posix(): path.read_bytes()
        for directory in ("corpus", "conformance")
        for path in sorted((workspace / directory).rglob("*"))
        if path.is_file()
    }


def _report(workspace: Path) -> dict[str, Any]:
    report: dict[str, Any] = json.loads((workspace / "report.json").read_text(encoding="utf-8"))
    return report


def test_build_identity_drift_is_proven_and_recertified_exactly(workspace: Path) -> None:
    original = _goldens(workspace)
    certified = json.loads(original["corpus/json_v1/manifest.json"])

    proven = _run_checker(workspace, "--engine-build-drift")

    assert proven.returncode == 0, proven.stderr.decode()
    assert b"only engine build identity differs" in proven.stdout
    proof = _report(workspace)
    assert proof["status"] == "passed"
    assert proof["diagnostics"] == []
    assert proof["rewritten"] == []
    assert proof["certified_identity"] == {
        "build_content_sha256": certified["certified_manifest"]["engine"]["build_content_sha256"],
        "compatibility_fingerprint": certified["certified_compatibility_fingerprint"],
    }
    assert proof["observed_identity"] != proof["certified_identity"]
    assert _goldens(workspace) == original

    recertified = _run_checker(workspace, "--engine-build-drift", "--write")

    assert recertified.returncode == 0, recertified.stderr.decode()
    rewritten = _goldens(workspace)
    changed = {path for path in original if rewritten[path] != original[path]}
    assert changed == {
        "corpus/gpkg_v2.json",
        "corpus/json_v1/manifest.json",
        *(f"corpus/json_v1/{case}.json" for case in certified["cases"]),
        "conformance/v1/cases.json",
        *(
            path
            for path in original
            if path.startswith(
                ("conformance/v1/expected-json/", "conformance/v1/expected-findings/")
            )
        ),
    }
    assert sorted(_report(workspace)["rewritten"]) == sorted(
        str(workspace / path) for path in changed
    )
    replacements = {
        (change["observed"], change["certified"]) for change in _report(workspace)["changes"]
    }
    assert {old for _, old in replacements} == {
        *proof["certified_identity"].values(),
        *(case["result_sha256"] for case in certified["cases"].values()),
        *(
            case["expected"]["json_sha256"]
            for case in json.loads(original["conformance/v1/cases.json"])["cases"]
            if case["expected"]["family"] == "result"
        ),
    }
    for path in changed:
        restored = rewritten[path]
        for new, old in replacements:
            restored = restored.replace(new.encode("ascii"), old.encode("ascii"))
        assert restored == original[path], path

    assert _run_checker(workspace, "--engine-build-drift").returncode == 0
    assert _report(workspace)["changes"] == []
    assert _run_checker(workspace).returncode == 0


def _edit_json(path: Path, edit: Callable[[Any], None]) -> None:
    document = json.loads(path.read_text(encoding="utf-8"))
    edit(document)
    path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", "utf-8")


def _reword_canonical_finding(
    workspace: Path, golden: str, record_hash: Callable[[Any, str], None]
) -> None:
    path = workspace / golden
    document = json.loads(path.read_bytes())
    document["findings"][0]["message"] = "Reworded."
    path.write_bytes(
        json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    )
    # Keep the recorded hash honest so only the semantic field can explain the drift.
    digest = f"sha256:{sha256(path.read_bytes()).hexdigest()}"
    manifest = (
        "corpus/json_v1/manifest.json"
        if golden.startswith("corpus/")
        else "conformance/v1/cases.json"
    )
    _edit_json(workspace / manifest, lambda document: record_hash(document, digest))


def _conformance_case(document: Any, case_id: str) -> Any:
    return next(case for case in document["cases"] if case["id"] == case_id)


@dataclass(frozen=True)
class SemanticDrift:
    golden: str
    diagnostic: bytes
    edit: Callable[[Any], None] | None = None
    record_hash: Callable[[Any, str], None] | None = None

    def apply(self, workspace: Path) -> None:
        if self.record_hash is not None:
            _reword_canonical_finding(workspace, self.golden, self.record_hash)
        elif self.edit is not None:
            _edit_json(workspace / self.golden, self.edit)


SEMANTIC_DRIFT = {
    "canonical_json": SemanticDrift(
        "corpus/json_v1/fail.json",
        b"$.findings[0].message",
        record_hash=lambda manifest, digest: manifest["cases"]["fail"].update(result_sha256=digest),
    ),
    "conformance_json": SemanticDrift(
        "conformance/v1/expected-json/boundary_wkt.json",
        b"$.findings[0].message",
        record_hash=lambda cases, digest: _conformance_case(cases, "boundary_wkt")[
            "expected"
        ].update(json_sha256=digest),
    ),
    "findings_geopackage": SemanticDrift(
        "conformance/v1/expected-findings/boundary_wkt.json",
        b"$.rows[0][4]",
        edit=lambda document: document["rows"][0].__setitem__(4, "Reworded."),
    ),
    "canonical_findings_geopackage": SemanticDrift(
        "corpus/gpkg_v2.json",
        b"$.cases.fail.findings",
        edit=lambda manifest: manifest["cases"]["fail"]["findings"][0].update(severity="warning"),
    ),
    "certified_manifest": SemanticDrift(
        "corpus/json_v1/manifest.json",
        b"$.certified_manifest.native_stack.gdal",
        edit=lambda manifest: manifest["certified_manifest"]["native_stack"].update(
            gdal="unreviewed"
        ),
    ),
    "canonical_summary": SemanticDrift(
        "corpus/json_v1/manifest.json",
        b"$.cases.fail.findings_total",
        edit=lambda manifest: manifest["cases"]["fail"].update(findings_total=99),
    ),
    "conformance_summary": SemanticDrift(
        "conformance/v1/cases.json",
        b"$.cases[invalid_contract].expected.exit_code",
        edit=lambda cases: _conformance_case(cases, "invalid_contract")["expected"].update(
            exit_code=0
        ),
    ),
    "error_diagnostic": SemanticDrift(
        "conformance/v1/expected-errors/invalid_contract.json",
        b"$.message",
        edit=lambda diagnostic: diagnostic.update(message="Reworded."),
    ),
    "result_hash_input": SemanticDrift(
        "conformance/v1/cases.json",
        b"$.cases[baseline_gpkg].contract.sha256 does not match",
        edit=lambda cases: _conformance_case(cases, "baseline_gpkg")["contract"].update(
            sha256="sha256:" + "0" * 64
        ),
    ),
}


@pytest.mark.parametrize("drift", SEMANTIC_DRIFT)
def test_semantic_drift_is_rejected_and_never_written(drift: str, workspace: Path) -> None:
    semantic_drift = SEMANTIC_DRIFT[drift]
    semantic_drift.apply(workspace)
    drifted = _goldens(workspace)

    rejected = _run_checker(workspace, "--engine-build-drift")

    assert rejected.returncode == 1
    assert semantic_drift.diagnostic in rejected.stderr
    assert semantic_drift.golden.encode("utf-8") in rejected.stderr
    assert b"build-identity-only recertification cannot accept" in rejected.stderr
    assert _report(workspace)["status"] == "failed"

    refused = _run_checker(workspace, "--engine-build-drift", "--write")

    assert refused.returncode == 1
    assert semantic_drift.diagnostic in refused.stderr
    assert b"No golden or certified manifest was changed." in refused.stderr
    assert _report(workspace)["rewritten"] == []
    assert _goldens(workspace) == drifted


def test_write_requires_engine_build_drift_mode(workspace: Path) -> None:
    original = _goldens(workspace)

    completed = _run_checker(workspace, "--write")

    assert completed.returncode == 2
    assert b"--write requires --engine-build-drift" in completed.stderr
    assert _goldens(workspace) == original


def test_write_refuses_a_golden_changed_after_the_proof(workspace: Path) -> None:
    probe = """
import sys
from pathlib import Path

from identity_drift import prove_identity_drift

root = Path(sys.argv[1])
proof = prove_identity_drift(
    "engine_build", root / "corpus/json_v1/manifest.json", root / "conformance/v1/cases.json"
)
assert proof.passed, proof.diagnostics
golden = root / "corpus/json_v1/fail.json"
golden.write_bytes(golden.read_bytes() + b" ")
try:
    proof.write()
except RuntimeError as error:
    print(error)
"""
    original = _goldens(workspace)

    completed = run(
        [executable, "-c", probe, str(workspace)],
        capture_output=True,
        check=False,
        timeout=120,
        env={**os.environ, "PYTHONPATH": os.pathsep.join((str(workspace / "src"), str(ROOT)))},
    )

    assert completed.returncode == 0, completed.stderr.decode()
    assert b"fail.json changed after the proof; nothing was written." in completed.stdout
    edited = _goldens(workspace)
    assert {path for path in original if edited[path] != original[path]} == {
        "corpus/json_v1/fail.json"
    }
    assert not any(path.endswith(".recertified") for path in edited)
