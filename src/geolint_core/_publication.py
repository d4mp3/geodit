from __future__ import annotations

import os
import stat
import tempfile
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field, replace
from hashlib import sha256
from pathlib import Path
from typing import BinaryIO

from geolint_core._canonical_json import serialize_validation_result_json
from geolint_core._errors import ArtifactGenerationError, ArtifactKind
from geolint_core._validation_result import ValidationResult
from geolint_core._verdict import Verdict

_JSON: ArtifactKind = "validation_result_json"
_FINDINGS: ArtifactKind = "findings_geopackage"
_UNSAFE = "An output destination is unsafe or could not be published."


@dataclass(frozen=True)
class CommitState:
    """Which artifacts one publication committed, and the Verdict they record."""

    verdict: Verdict
    json_committed: bool
    findings_committed: bool


@dataclass(frozen=True, eq=False)
class PublicationPlan:
    """Checked artifact destinations, made by plan_publication."""

    _json_destination: Path | BinaryIO = field(repr=False)
    _findings_destination: Path | None = field(repr=False)
    _replace: bool = field(repr=False)
    _inputs: tuple[Path, ...] = field(repr=False)

    @property
    def json_destination(self) -> Path | BinaryIO:
        return self._json_destination

    @property
    def findings_destination(self) -> Path | None:
        return self._findings_destination

    @property
    def replace(self) -> bool:
        return self._replace

    def _file_destinations(self) -> list[tuple[ArtifactKind, Path]]:
        destinations: list[tuple[ArtifactKind, Path]] = []
        if isinstance(self._json_destination, Path):
            destinations.append((_JSON, self._json_destination))
        if self._findings_destination is not None:
            destinations.append((_FINDINGS, self._findings_destination))
        return destinations

    def _check_destination(self, kind: ArtifactKind, destination: Path) -> None:
        try:
            if not destination.parent.is_dir():
                raise _unsafe(kind)
            try:
                target = destination.lstat()
            except FileNotFoundError:
                pass
            else:
                if not stat.S_ISREG(target.st_mode) or not self._replace:
                    raise _unsafe(kind)
            if any(_same_target(destination, source) for source in self._inputs):
                raise _unsafe(kind)
        except (OSError, RuntimeError) as error:
            raise _unsafe(kind) from error


def plan_publication(
    json_destination: str | Path | BinaryIO,
    findings_destination: str | Path | None,
    *,
    replace: bool,
    inputs: Iterable[str | Path],
) -> PublicationPlan:
    if isinstance(json_destination, str | Path):
        json_destination = Path(json_destination)
    elif not (
        callable(getattr(json_destination, "write", None))
        and callable(getattr(json_destination, "flush", None))
    ):
        raise _invalid_request(_JSON)
    if findings_destination is not None:
        if not isinstance(findings_destination, str | Path):
            raise _invalid_request(_FINDINGS)
        findings_destination = Path(findings_destination)
    if not isinstance(replace, bool):
        raise _invalid_request(_JSON)
    try:
        input_paths = tuple(Path(path) for path in inputs)
    except TypeError as error:
        raise _invalid_request(_JSON) from error

    plan = PublicationPlan(json_destination, findings_destination, replace, input_paths)
    destinations = plan._file_destinations()
    for index, (kind, destination) in enumerate(destinations):
        plan._check_destination(kind, destination)
        try:
            distinct = not any(
                _same_target(destination, other) for _, other in destinations[index + 1 :]
            )
        except (OSError, RuntimeError) as error:
            raise _unsafe(kind) from error
        if not distinct:
            raise _unsafe(kind)
    return plan


def publish_validation_result(plan: PublicationPlan, result: ValidationResult) -> CommitState:
    if not isinstance(plan, PublicationPlan):
        raise _invalid_request(_JSON)
    if not isinstance(result, ValidationResult):
        raise ArtifactGenerationError(
            "invalid_validation_result",
            "A completed Validation Result is required.",
            artifact_kind=_JSON,
        )

    commit_state = CommitState(result.verdict, json_committed=False, findings_committed=False)
    with _committing(_JSON, commit_state):
        # The GeoPackage result hash must identify exactly these published bytes.
        canonical_json = serialize_validation_result_json(result)
        destination = plan.json_destination
        if isinstance(destination, Path):
            _publish_file(
                plan,
                _JSON,
                destination,
                suffix=".tmp",
                stage=lambda staged: staged.write_bytes(canonical_json),
                verify=lambda staged: _verify_bytes(staged, canonical_json),
            )
        else:
            destination.write(canonical_json)
            destination.flush()
    commit_state = replace(commit_state, json_committed=True)

    findings_destination = plan.findings_destination
    if findings_destination is None:
        return commit_state
    with _committing(_FINDINGS, commit_state):
        # Imported lazily so that planning a publication never loads projection libraries.
        from geolint_core._findings_geopackage import (
            verify_findings_geopackage,
            write_findings_geopackage,
        )

        result_sha256 = f"sha256:{sha256(canonical_json).hexdigest()}"
        _publish_file(
            plan,
            _FINDINGS,
            findings_destination,
            suffix=".gpkg",
            stage=lambda staged: write_findings_geopackage(result, result_sha256, staged),
            verify=lambda staged: verify_findings_geopackage(staged, len(result.findings)),
        )
    return replace(commit_state, findings_committed=True)


_FALLBACK_FAILURES: dict[ArtifactKind, tuple[str, str]] = {
    _JSON: ("validation_result_json_failed", "The canonical JSON could not be published."),
    _FINDINGS: ("findings_geopackage_failed", "The Findings GeoPackage could not be created."),
}


@contextmanager
def _committing(kind: ArtifactKind, commit_state: CommitState) -> Iterator[None]:
    try:
        yield
    except ArtifactGenerationError as error:
        raise ArtifactGenerationError(
            error.code,
            error.message,
            artifact_kind=kind,
            commit_state=commit_state,
            details=error.details,
        ) from error
    except Exception as error:
        code, message = _FALLBACK_FAILURES[kind]
        raise ArtifactGenerationError(
            code, message, artifact_kind=kind, commit_state=commit_state
        ) from error


def _publish_file(
    plan: PublicationPlan,
    kind: ArtifactKind,
    destination: Path,
    *,
    suffix: str,
    stage: Callable[[Path], object],
    verify: Callable[[Path], None],
) -> None:
    staged_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix=f".{destination.name}.", suffix=suffix, dir=destination.parent, delete=False
        ) as staged:
            staged_path = Path(staged.name)
        stage(staged_path)
        # Opened for writing because Windows refuses to flush a read-only handle.
        with staged_path.open("r+b") as staged_file:
            staged_file.flush()
            os.fsync(staged_file.fileno())
        verify(staged_path)
        plan._check_destination(kind, destination)
        if plan.replace:
            os.replace(staged_path, destination)
        else:
            # A hard link fails if another writer created the destination since the check.
            os.link(staged_path, destination)
    finally:
        if staged_path is not None:
            with suppress(OSError):
                staged_path.unlink(missing_ok=True)


def _verify_bytes(staged: Path, expected: bytes) -> None:
    if staged.read_bytes() != expected:
        raise OSError("staged JSON differs from canonical JSON")


def _same_target(left: Path, right: Path) -> bool:
    if left.resolve(strict=False) == right.resolve(strict=False):
        return True
    try:
        return left.samefile(right)
    except OSError:
        return False


def _unsafe(kind: ArtifactKind) -> ArtifactGenerationError:
    return ArtifactGenerationError("invalid_artifact_destination", _UNSAFE, artifact_kind=kind)


def _invalid_request(kind: ArtifactKind) -> ArtifactGenerationError:
    return ArtifactGenerationError(
        "invalid_artifact_request",
        "The artifact publication request is invalid.",
        artifact_kind=kind,
    )
