from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from subprocess import CompletedProcess, run
from sys import executable

import pytest

from identity_drift import NATIVE_STACK
from test_engine_build_drift import SEMANTIC_DRIFT, _goldens, _report

ROOT = Path(__file__).parent
CHECKER = ROOT / "check_linux_certification.py"
# A valid PEP 440 version: pyogrio parses Shapely's version when it is imported.
PROBE_SHAPELY = "2.1.2.post1"

pytestmark = pytest.mark.ci_only


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    # Without installing another wheel, the smallest real native stack drift is
    # Shapely reporting a new version while every geometry result stays the same.
    (tmp_path / "site").mkdir()
    (tmp_path / "site/sitecustomize.py").write_text(
        f"import shapely\n\nshapely.__version__ = {PROBE_SHAPELY!r}\n", encoding="utf-8"
    )
    shutil.copytree(
        ROOT.parent / "src", tmp_path / "src", ignore=shutil.ignore_patterns("__pycache__")
    )
    shutil.copytree(ROOT / "corpus", tmp_path / "corpus")
    shutil.copytree(
        ROOT / "conformance/v1",
        tmp_path / "conformance/v1",
        ignore=shutil.ignore_patterns("generators"),
    )
    return tmp_path


def _run_checker(workspace: Path, *options: str) -> CompletedProcess[bytes]:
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
            "PYTHONPATH": os.pathsep.join((str(workspace / "site"), str(workspace / "src"))),
        },
    )


def test_native_stack_drift_is_proven_and_recertified_exactly(workspace: Path) -> None:
    original = _goldens(workspace)
    certified = json.loads(original["corpus/json_v1/manifest.json"])
    native_stack = certified["certified_manifest"]["native_stack"]

    proven = _run_checker(workspace, "--native-stack-drift")

    assert proven.returncode == 0, proven.stderr.decode()
    assert b"only native stack differs" in proven.stdout
    proof = _report(workspace)
    assert proof["mode"] == "native_stack_drift"
    assert proof["status"] == "passed"
    assert proof["diagnostics"] == []
    assert proof["certified_identity"] == {
        **{member: native_stack[member] for member in NATIVE_STACK},
        "compatibility_fingerprint": certified["certified_compatibility_fingerprint"],
    }
    observed = proof["observed_identity"]
    assert observed["shapely"] == PROBE_SHAPELY
    assert observed["compatibility_fingerprint"] != certified["certified_compatibility_fingerprint"]
    assert {member: observed[member] for member in NATIVE_STACK if member != "shapely"} == {
        member: native_stack[member] for member in NATIVE_STACK if member != "shapely"
    }
    assert _goldens(workspace) == original

    recertified = _run_checker(workspace, "--native-stack-drift", "--write")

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
    replacements = {
        (change["observed"], change["certified"]) for change in _report(workspace)["changes"]
    }
    assert (PROBE_SHAPELY, native_stack["shapely"]) in replacements
    # Reverting the recorded replacements restores every file byte for byte: the
    # rewrite touched nothing but the native stack, the fingerprint and their hashes.
    for path in changed:
        restored = rewritten[path]
        for new, old in replacements:
            restored = restored.replace(new.encode("ascii"), old.encode("ascii"))
        assert restored == original[path], path

    assert _run_checker(workspace, "--native-stack-drift").returncode == 0
    assert _report(workspace)["changes"] == []
    assert _run_checker(workspace).returncode == 0


@pytest.mark.parametrize(
    ("mode", "foreign_member"),
    [
        ("--native-stack-drift", b"engine.build_content_sha256"),
        ("--engine-build-drift", b"native_stack.shapely"),
    ],
)
def test_each_mode_rejects_the_other_kind_of_drift(
    mode: str, foreign_member: bytes, workspace: Path
) -> None:
    with (workspace / "src/geodit_core/__init__.py").open("a", encoding="utf-8") as source:
        source.write("# Build-identity-only probe.\n")
    original = _goldens(workspace)

    rejected = _run_checker(workspace, mode, "--write")

    assert rejected.returncode == 1
    assert foreign_member in rejected.stderr
    assert b"No golden or certified manifest was changed." in rejected.stderr
    assert _goldens(workspace) == original


@pytest.mark.parametrize("drift", SEMANTIC_DRIFT)
def test_semantic_drift_is_rejected_and_never_written(drift: str, workspace: Path) -> None:
    semantic_drift = SEMANTIC_DRIFT[drift]
    semantic_drift.apply(workspace)
    drifted = _goldens(workspace)
    # The engine mode reports a reviewed native version it may not rewrite; this mode
    # may rewrite it, so it reports the goldens that are off the certified version.
    diagnostic = (
        b"native_stack.gdal is" if drift == "certified_manifest" else semantic_drift.diagnostic
    )

    rejected = _run_checker(workspace, "--native-stack-drift", "--write")

    assert rejected.returncode == 1
    assert b"native-stack-only recertification cannot accept" in rejected.stderr
    assert diagnostic in rejected.stderr
    assert _report(workspace)["rewritten"] == []
    assert _goldens(workspace) == drifted


def test_drift_modes_are_mutually_exclusive(workspace: Path) -> None:
    original = _goldens(workspace)

    completed = _run_checker(workspace, "--engine-build-drift", "--native-stack-drift")

    assert completed.returncode == 2
    assert b"not allowed with argument" in completed.stderr
    assert _goldens(workspace) == original
