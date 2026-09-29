from __future__ import annotations

import os
import stat
import tempfile
from contextlib import suppress
from pathlib import Path
from typing import Literal

from geolint_core import ArtifactGenerationError

_ArtifactKind = Literal["json", "findings"]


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


def preflight_outputs(
    json_path: Path,
    findings_path: Path | None,
    *,
    replace: bool,
    delivery_package: Path,
    contract_path: Path,
    execution_profile: Path | None,
    json_committed: bool = False,
) -> None:
    inputs = [contract_path]
    if delivery_package != Path("-"):
        inputs.append(delivery_package)
    if execution_profile is not None:
        inputs.append(execution_profile)
    outputs: list[tuple[Path, _ArtifactKind]] = []
    if json_path != Path("-"):
        outputs.append((json_path, "json"))
    if findings_path is not None:
        outputs.append((findings_path, "findings"))
    for index, (output, kind) in enumerate(outputs):
        if not (json_committed and kind == "json"):
            _check_destination(output, kind, replace)
        try:
            if any(_same_target(output, source) for source in inputs):
                raise _failure(kind, "An output destination aliases an input.")
            if any(_same_target(output, other) for other, _ in outputs[index + 1 :]):
                raise _failure(kind, "Output destinations must be distinct.")
        except (OSError, RuntimeError) as error:
            raise _failure(kind, "An output destination is unsafe.") from error


def publish_json(data: bytes, destination: Path, *, replace: bool) -> None:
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
