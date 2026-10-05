from __future__ import annotations

import os
import stat
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import click

# Core functions are looked up on the package so tests can substitute the public function.
import geolint_core
from geolint_core import ArtifactGenerationError, ValidationResult, Verdict

_ArtifactKind = Literal["json", "findings"]
_STDOUT = Path("-")


@dataclass(frozen=True)
class CommitState:
    verdict: Verdict
    json_committed: bool
    findings_committed: bool


class ArtifactFailure(Exception):
    """An output could not be published.

    A destination that fails its check before validation belongs to no publication yet, so
    only failures after validation name the artifact and its commit state.
    """

    def __init__(
        self,
        code: str,
        artifact: _ArtifactKind | None = None,
        commit_state: CommitState | None = None,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.artifact = artifact
        self.commit_state = commit_state


@dataclass(frozen=True)
class Outputs:
    """Checked output destinations; a missing JSON path means canonical JSON goes to stdout."""

    json_path: Path | None
    findings_path: Path | None
    replace: bool
    inputs: tuple[Path, ...]


def _failure(kind: _ArtifactKind, message: str) -> ArtifactGenerationError:
    return ArtifactGenerationError(
        "invalid_artifact_destination",
        message,
        artifact_kind="validation_result_json" if kind == "json" else "findings_geopackage",
    )


def _identity(path: Path) -> Path:
    return path.resolve(strict=False)


def _same_target(left: Path, right: Path) -> bool:
    if _identity(left) == _identity(right):
        return True
    try:
        return left.samefile(right)
    except OSError:
        return False


def _check_destination(path: Path, kind: _ArtifactKind, replace: bool) -> None:
    label = "JSON" if kind == "json" else "Findings GeoPackage"
    message = f"The {label} destination is unsafe or already exists."
    try:
        if not path.parent.is_dir():
            raise _failure(kind, message)
        try:
            target = path.lstat()
        except FileNotFoundError:
            return
        if not stat.S_ISREG(target.st_mode) or not replace:
            raise _failure(kind, message)
    except (OSError, RuntimeError) as error:
        raise _failure(kind, message) from error


def _preflight(outputs: Outputs, *, json_committed: bool = False) -> None:
    destinations: list[tuple[Path, _ArtifactKind]] = []
    if outputs.json_path is not None:
        destinations.append((outputs.json_path, "json"))
    if outputs.findings_path is not None:
        destinations.append((outputs.findings_path, "findings"))
    for index, (output, kind) in enumerate(destinations):
        if not (json_committed and kind == "json"):
            _check_destination(output, kind, outputs.replace)
        try:
            if any(_same_target(output, source) for source in outputs.inputs):
                raise _failure(kind, "An output destination aliases an input.")
            if any(_same_target(output, other) for other, _ in destinations[index + 1 :]):
                raise _failure(kind, "Output destinations must be distinct.")
        except (OSError, RuntimeError) as error:
            raise _failure(kind, "An output destination is unsafe.") from error


def plan_outputs(
    json_path: Path, findings_path: Path | None, *, replace: bool, inputs: tuple[Path, ...]
) -> Outputs:
    """Check the destinations before any input is read."""

    outputs = Outputs(None if json_path == _STDOUT else json_path, findings_path, replace, inputs)
    try:
        _preflight(outputs)
    except ArtifactGenerationError as error:
        raise ArtifactFailure(error.code) from error
    return outputs


@contextmanager
def _committing(
    artifact: _ArtifactKind, fallback_code: str, commit_state: CommitState
) -> Iterator[None]:
    try:
        yield
    except ArtifactGenerationError as error:
        raise ArtifactFailure(error.code, artifact, commit_state) from error
    except Exception as error:
        raise ArtifactFailure(fallback_code, artifact, commit_state) from error


def publish(outputs: Outputs, result: ValidationResult) -> None:
    """Publish canonical JSON, then the Findings GeoPackage, after validation completed."""

    with _committing(
        "json", "validation_result_json_failed", CommitState(result.verdict, False, False)
    ):
        canonical_json = geolint_core.serialize_validation_result_json(result)
        if outputs.json_path is None:
            stdout = click.get_binary_stream("stdout")
            stdout.write(canonical_json)
            stdout.flush()
        else:
            _preflight(outputs)
            _publish_json(canonical_json, outputs.json_path, replace=outputs.replace)
    if outputs.findings_path is None:
        return
    with _committing(
        "findings", "findings_geopackage_failed", CommitState(result.verdict, True, False)
    ):
        _preflight(outputs, json_committed=outputs.json_path is not None)
        geolint_core.write_findings_geopackage(
            result, outputs.findings_path, replace=outputs.replace
        )


def _publish_json(data: bytes, destination: Path, *, replace: bool) -> None:
    staged_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent, delete=False
        ) as staged:
            staged_path = Path(staged.name)
            staged.write(data)
            staged.flush()
            os.fsync(staged.fileno())
        if staged_path.read_bytes() != data:
            raise OSError("staged JSON differs from canonical JSON")
        _check_destination(destination, "json", replace)
        if replace:
            os.replace(staged_path, destination)
        else:
            # A hard link prevents a concurrent writer from replacing a destination we did not own.
            os.link(staged_path, destination)
    except ArtifactGenerationError:
        raise
    except OSError as error:
        raise ArtifactGenerationError(
            "validation_result_json_failed",
            "The canonical JSON could not be published.",
            artifact_kind="validation_result_json",
        ) from error
    finally:
        if staged_path is not None:
            with suppress(OSError):
                staged_path.unlink(missing_ok=True)
