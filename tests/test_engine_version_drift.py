from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from test_engine_build_drift import SEMANTIC_DRIFT, _goldens, _report, _run_checker

ROOT = Path(__file__).parent
VERSION_FILE = "src/geodit_core/_version.py"
PROBE_VERSION = "99.0.0"

pytestmark = pytest.mark.ci_only


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    # A release edits only the version file, which moves the version and the build hash.
    shutil.copytree(
        ROOT.parent / "src", tmp_path / "src", ignore=shutil.ignore_patterns("__pycache__")
    )
    version_file = tmp_path / VERSION_FILE
    source = version_file.read_text(encoding="utf-8")
    certified = json.loads((ROOT / "corpus/json_v1/manifest.json").read_text(encoding="utf-8"))
    released = source.replace(
        f'"{certified["certified_manifest"]["engine"]["version"]}"', f'"{PROBE_VERSION}"'
    )
    assert released != source
    version_file.write_text(released, encoding="utf-8")
    shutil.copytree(ROOT / "corpus", tmp_path / "corpus")
    shutil.copytree(
        ROOT / "conformance/v1",
        tmp_path / "conformance/v1",
        ignore=shutil.ignore_patterns("generators"),
    )
    return tmp_path


def test_engine_version_drift_is_proven_and_recertified_exactly(workspace: Path) -> None:
    original = _goldens(workspace)
    certified = json.loads(original["corpus/json_v1/manifest.json"])
    engine = certified["certified_manifest"]["engine"]

    proven = _run_checker(workspace, "--engine-version-drift")

    assert proven.returncode == 0, proven.stderr.decode()
    assert b"only engine version differs" in proven.stdout
    proof = _report(workspace)
    assert proof["mode"] == "engine_version_drift"
    assert proof["status"] == "passed"
    assert proof["diagnostics"] == []
    assert proof["certified_identity"] == {
        "engine_version": engine["version"],
        "build_content_sha256": engine["build_content_sha256"],
        "compatibility_fingerprint": certified["certified_compatibility_fingerprint"],
    }
    observed = proof["observed_identity"]
    assert observed["engine_version"] == PROBE_VERSION
    assert observed["build_content_sha256"] != engine["build_content_sha256"]
    assert _goldens(workspace) == original

    recertified = _run_checker(workspace, "--engine-version-drift", "--write")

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
    changes = _report(workspace)["changes"]
    assert {change["field"].rsplit(".", 1)[-1] for change in changes} >= {
        "version",
        "engine_version",
    }
    # Reverting the recorded replacements restores every file byte for byte: the
    # rewrite touched nothing but the version, the build identity and their hashes.
    replacements = {(change["observed"], change["certified"]) for change in changes}
    for path in changed:
        restored = rewritten[path]
        for new, old in replacements:
            restored = restored.replace(new.encode("ascii"), old.encode("ascii"))
        assert restored == original[path], path

    assert _run_checker(workspace, "--engine-version-drift").returncode == 0
    assert _report(workspace)["changes"] == []
    assert _run_checker(workspace).returncode == 0


def test_build_identity_mode_rejects_a_new_engine_version(workspace: Path) -> None:
    original = _goldens(workspace)

    rejected = _run_checker(workspace, "--engine-build-drift", "--write")

    assert rejected.returncode == 1
    assert b"$.provenance.engine_version differs" in rejected.stderr
    assert b"engine.version differs" in rejected.stderr
    assert b"No golden or certified manifest was changed." in rejected.stderr
    assert _goldens(workspace) == original


def test_engine_version_mode_rejects_native_stack_drift(workspace: Path) -> None:
    (workspace / "site").mkdir()
    (workspace / "site/sitecustomize.py").write_text(
        "import shapely\n\nshapely.__version__ = '2.1.2.post1'\n", encoding="utf-8"
    )
    original = _goldens(workspace)

    rejected = _run_checker(
        workspace, "--engine-version-drift", "--write", pythonpath=(workspace / "site",)
    )

    assert rejected.returncode == 1
    assert b"native_stack.shapely" in rejected.stderr
    assert b"No golden or certified manifest was changed." in rejected.stderr
    assert _goldens(workspace) == original


@pytest.mark.parametrize("drift", SEMANTIC_DRIFT)
def test_semantic_drift_is_rejected_and_never_written(drift: str, workspace: Path) -> None:
    semantic_drift = SEMANTIC_DRIFT[drift]
    semantic_drift.apply(workspace)
    drifted = _goldens(workspace)

    rejected = _run_checker(workspace, "--engine-version-drift", "--write")

    assert rejected.returncode == 1
    assert b"engine-version-only recertification cannot accept" in rejected.stderr
    assert semantic_drift.diagnostic in rejected.stderr
    assert _report(workspace)["rewritten"] == []
    assert _goldens(workspace) == drifted
