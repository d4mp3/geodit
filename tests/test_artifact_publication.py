"""Artifact publication through the public core interface, into temporary directories."""

from __future__ import annotations

import os
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import BinaryIO, cast

import pytest

from geolint_core import (
    ArtifactGenerationError,
    CommitState,
    PublicationPlan,
    ValidationResult,
    Verdict,
    plan_publication,
    publish_validation_result,
    serialize_validation_result_json,
)
from gpkg_inspector import inspect_findings
from support.validation import validate

CORPUS = Path(__file__).parent / "corpus" / "json_v1"
JSON, FINDINGS = "validation_result_json", "findings_geopackage"


def _result(case: str) -> ValidationResult:
    return validate((CORPUS / "point.gpkg").read_bytes(), (CORPUS / f"{case}.yml").read_bytes())


def _listing(directory: Path) -> list[str]:
    return sorted(path.name for path in directory.iterdir())


def test_both_artifacts_are_published_and_the_geopackage_identifies_the_published_json(
    tmp_path: Path,
) -> None:
    result = _result("fail")
    json_path, findings_path = tmp_path / "result.json", tmp_path / "findings.gpkg"

    plan = plan_publication(json_path, findings_destination=findings_path)
    commit_state = publish_validation_result(plan, result)

    assert commit_state == CommitState(Verdict.FAIL, json_committed=True, findings_committed=True)
    published = json_path.read_bytes()
    assert published == serialize_validation_result_json(result)
    result_hash = inspect_findings(findings_path)["result"][0][4]
    assert result_hash == f"sha256:{sha256(published).hexdigest()}"
    assert _listing(tmp_path) == ["findings.gpkg", "result.json"]


def test_canonical_json_is_published_to_a_binary_stream(tmp_path: Path) -> None:
    result = _result("pass")
    stream = BytesIO()

    commit_state = publish_validation_result(
        plan_publication(stream, findings_destination=str(tmp_path / "findings.gpkg")), result
    )

    assert commit_state == CommitState(Verdict.PASS, json_committed=True, findings_committed=True)
    assert stream.getvalue() == serialize_validation_result_json(result)
    assert inspect_findings(tmp_path / "findings.gpkg")["result"][0][4] == (
        f"sha256:{sha256(stream.getvalue()).hexdigest()}"
    )


def test_a_failing_stream_reports_nothing_committed(tmp_path: Path) -> None:
    class BrokenStream:
        def write(self, _data: bytes) -> int:
            raise BrokenPipeError("closed pipe")

        def flush(self) -> None:
            raise BrokenPipeError("closed pipe")

    plan = plan_publication(
        cast(BinaryIO, BrokenStream()), findings_destination=tmp_path / "findings.gpkg"
    )

    with pytest.raises(ArtifactGenerationError) as error:
        publish_validation_result(plan, _result("fail"))

    assert (error.value.code, error.value.artifact_kind) == ("validation_result_json_failed", JSON)
    assert error.value.message == "The canonical JSON could not be published."
    assert error.value.commit_state == CommitState(
        Verdict.FAIL, json_committed=False, findings_committed=False
    )
    assert _listing(tmp_path) == []


def test_a_result_that_cannot_be_serialised_publishes_nothing(tmp_path: Path) -> None:
    result = _result("fail")
    finding = replace(result.findings[0], details={"unserialisable": {1, 2}})
    unserialisable = replace(result, findings=(finding, *result.findings[1:]))
    plan = plan_publication(
        tmp_path / "result.json", findings_destination=tmp_path / "findings.gpkg"
    )

    with pytest.raises(ArtifactGenerationError) as error:
        publish_validation_result(plan, unserialisable)

    assert (error.value.code, error.value.artifact_kind) == ("invalid_result_value", JSON)
    assert error.value.message == "The Validation Result cannot be serialized as JSON."
    assert error.value.commit_state == CommitState(
        Verdict.FAIL, json_committed=False, findings_committed=False
    )
    assert _listing(tmp_path) == []


def _unsafe_destination(tmp_path: Path, kind: str) -> Path:
    destination = tmp_path / "artifact"
    if kind == "directory":
        destination.mkdir()
    elif kind == "dangling_symlink":
        try:
            destination.symlink_to(tmp_path / "absent")
        except OSError:
            pytest.skip("symlinks are unavailable")
    elif kind == "missing_parent":
        destination = tmp_path / "absent" / "artifact"
    elif kind == "fifo":
        if not hasattr(os, "mkfifo"):
            pytest.skip("FIFOs are unavailable")
        os.mkfifo(destination)
    return destination


def _plan_one(artifact: str, destination: Path, **options: object) -> PublicationPlan:
    if artifact == JSON:
        return plan_publication(destination, **options)  # type: ignore[arg-type]
    return plan_publication(BytesIO(), findings_destination=destination, **options)  # type: ignore[arg-type]


@pytest.mark.parametrize("kind", ["directory", "dangling_symlink", "missing_parent", "fifo"])
@pytest.mark.parametrize("artifact", [JSON, FINDINGS])
def test_planning_rejects_an_unsafe_destination_even_with_replace(
    tmp_path: Path, kind: str, artifact: str
) -> None:
    destination = _unsafe_destination(tmp_path, kind)

    with pytest.raises(ArtifactGenerationError) as error:
        _plan_one(artifact, destination, replace=True)

    assert (error.value.code, error.value.artifact_kind) == (
        "invalid_artifact_destination",
        artifact,
    )
    assert error.value.message == "An output destination is unsafe or could not be published."
    assert error.value.commit_state is None
    assert error.value.details == {}


@pytest.mark.parametrize("artifact", [JSON, FINDINGS])
def test_planning_rejects_an_existing_destination_unless_replacing(
    tmp_path: Path, artifact: str
) -> None:
    destination = tmp_path / "artifact"
    destination.write_bytes(b"original")

    with pytest.raises(ArtifactGenerationError) as error:
        _plan_one(artifact, destination)

    assert (error.value.code, error.value.artifact_kind) == (
        "invalid_artifact_destination",
        artifact,
    )
    assert _plan_one(artifact, destination, replace=True).replace is True
    assert destination.read_bytes() == b"original"


@pytest.mark.parametrize("artifact", [JSON, FINDINGS])
def test_planning_rejects_a_destination_aliasing_an_input_even_with_replace(
    tmp_path: Path, artifact: str
) -> None:
    contract = tmp_path / "contract.yml"
    contract.write_bytes(b"original")
    alias = tmp_path / "alias"
    os.link(contract, alias)

    for destination in (contract, alias):
        with pytest.raises(ArtifactGenerationError) as error:
            _plan_one(artifact, destination, replace=True, inputs=[str(contract)])
        assert (error.value.code, error.value.artifact_kind) == (
            "invalid_artifact_destination",
            artifact,
        )
    assert contract.read_bytes() == b"original"


def test_planning_rejects_duplicate_destinations(tmp_path: Path) -> None:
    (tmp_path / "nested").mkdir()

    with pytest.raises(ArtifactGenerationError) as error:
        plan_publication(
            tmp_path / "same", findings_destination=tmp_path / "nested" / ".." / "same"
        )

    assert (error.value.code, error.value.artifact_kind) == ("invalid_artifact_destination", JSON)
    assert _listing(tmp_path) == ["nested"]


def test_invalid_requests_are_typed_artifact_failures(tmp_path: Path) -> None:
    invalid_requests = (
        lambda: plan_publication(cast(Path, object())),
        lambda: plan_publication(BytesIO(), findings_destination=cast(Path, 1)),
        lambda: plan_publication(BytesIO(), replace=cast(bool, "yes")),
        lambda: plan_publication(BytesIO(), inputs=cast(list[Path], [1])),
        lambda: publish_validation_result(cast(PublicationPlan, object()), _result("pass")),
    )
    for request in invalid_requests:
        with pytest.raises(ArtifactGenerationError) as error:
            request()
        assert error.value.code == "invalid_artifact_request"
        assert error.value.commit_state is None

    with pytest.raises(ArtifactGenerationError) as error:
        publish_validation_result(
            plan_publication(tmp_path / "result.json"), cast(ValidationResult, object())
        )
    assert error.value.code == "invalid_validation_result"
    assert error.value.commit_state is None
    assert _listing(tmp_path) == []


def test_publishing_rechecks_a_destination_created_after_planning(tmp_path: Path) -> None:
    result = _result("fail")
    json_path, findings_path = tmp_path / "result.json", tmp_path / "findings.gpkg"
    plan = plan_publication(json_path, findings_destination=findings_path)
    findings_path.write_bytes(b"created later")

    with pytest.raises(ArtifactGenerationError) as error:
        publish_validation_result(plan, result)

    assert (error.value.code, error.value.artifact_kind) == (
        "invalid_artifact_destination",
        FINDINGS,
    )
    assert error.value.commit_state == CommitState(
        Verdict.FAIL, json_committed=True, findings_committed=False
    )
    assert findings_path.read_bytes() == b"created later"
    assert json_path.read_bytes() == serialize_validation_result_json(result)
    assert _listing(tmp_path) == ["findings.gpkg", "result.json"]


@pytest.mark.parametrize("artifact", [JSON, FINDINGS])
def test_a_hard_link_commit_never_overwrites_a_destination_created_by_a_racing_writer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, artifact: str
) -> None:
    result = _result("fail")
    json_path, findings_path = tmp_path / "result.json", tmp_path / "findings.gpkg"
    racing = json_path if artifact == JSON else findings_path
    plan = plan_publication(json_path, findings_destination=findings_path)
    link = os.link

    def race_then_link(source: Path, destination: Path) -> None:
        if Path(destination) == racing:
            racing.write_bytes(b"racing writer")
        link(source, destination)

    monkeypatch.setattr(os, "link", race_then_link)
    with pytest.raises(ArtifactGenerationError) as error:
        publish_validation_result(plan, result)

    assert error.value.artifact_kind == artifact
    assert racing.read_bytes() == b"racing writer"
    if artifact == JSON:
        assert error.value.code == "validation_result_json_failed"
        assert error.value.details == {
            "verdict": "fail",
            "json_committed": False,
            "findings_committed": False,
        }
        assert _listing(tmp_path) == ["result.json"]
    else:
        assert error.value.code == "findings_geopackage_failed"
        assert error.value.message == "The Findings GeoPackage could not be created."
        assert error.value.details == {
            "verdict": "fail",
            "json_committed": True,
            "findings_committed": False,
        }
        assert json_path.read_bytes() == serialize_validation_result_json(result)
        assert _listing(tmp_path) == ["findings.gpkg", "result.json"]


def test_replacing_commits_both_artifacts_atomically_over_existing_files(tmp_path: Path) -> None:
    result = _result("fail")
    json_path, findings_path = tmp_path / "result.json", tmp_path / "findings.gpkg"
    json_path.write_bytes(b"old json")
    findings_path.write_bytes(b"old findings")

    commit_state = publish_validation_result(
        plan_publication(json_path, findings_destination=findings_path, replace=True), result
    )

    assert commit_state == CommitState(Verdict.FAIL, json_committed=True, findings_committed=True)
    assert json_path.read_bytes() == serialize_validation_result_json(result)
    assert len(inspect_findings(findings_path)["rows"]) == len(result.findings)
    assert _listing(tmp_path) == ["findings.gpkg", "result.json"]


@pytest.mark.parametrize("artifact", [JSON, FINDINGS])
def test_a_failed_replace_keeps_the_existing_file_and_cleans_up_the_staged_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, artifact: str
) -> None:
    result = _result("fail")
    json_path, findings_path = tmp_path / "result.json", tmp_path / "findings.gpkg"
    json_path.write_bytes(b"old json")
    findings_path.write_bytes(b"old findings")
    failing = json_path if artifact == JSON else findings_path
    plan = plan_publication(json_path, findings_destination=findings_path, replace=True)
    os_replace = os.replace

    def deny_replace(source: Path, destination: Path) -> None:
        if Path(destination) == failing:
            raise OSError("injected failure")
        os_replace(source, destination)

    monkeypatch.setattr(os, "replace", deny_replace)
    with pytest.raises(ArtifactGenerationError) as error:
        publish_validation_result(plan, result)

    assert error.value.artifact_kind == artifact
    assert failing.read_bytes() == (b"old json" if artifact == JSON else b"old findings")
    assert error.value.commit_state == CommitState(
        Verdict.FAIL, json_committed=artifact == FINDINGS, findings_committed=False
    )
    assert _listing(tmp_path) == ["findings.gpkg", "result.json"]


@pytest.mark.parametrize("failing_call,artifact", [(1, JSON), (2, FINDINGS)])
def test_each_staged_file_is_synced_to_disk_before_it_is_committed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failing_call: int, artifact: str
) -> None:
    result = _result("fail")
    plan = plan_publication(
        tmp_path / "result.json", findings_destination=tmp_path / "findings.gpkg"
    )
    fsync = os.fsync
    calls = 0

    def fail_one_fsync(descriptor: int) -> None:
        nonlocal calls
        calls += 1
        if calls == failing_call:
            raise OSError("injected failure")
        fsync(descriptor)

    monkeypatch.setattr(os, "fsync", fail_one_fsync)
    with pytest.raises(ArtifactGenerationError) as error:
        publish_validation_result(plan, result)

    assert error.value.artifact_kind == artifact
    assert error.value.commit_state == CommitState(
        Verdict.FAIL, json_committed=artifact == FINDINGS, findings_committed=False
    )
    assert _listing(tmp_path) == ([] if artifact == JSON else ["result.json"])
