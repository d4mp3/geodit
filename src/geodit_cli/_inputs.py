from __future__ import annotations

import sys
from pathlib import Path

# Core functions are looked up on the package so tests can substitute the public function.
import geodit_core
from geodit_cli import _streams
from geodit_core import ResourceBudget, ValidationContract

_STDIN = Path("-")


class ContractAccessFailure(Exception):
    """The local Validation Contract bytes could not be captured."""


class DatasetArtifactAccessFailure(Exception):
    """The local Dataset Artifact bytes could not be captured."""


def local_input_files(
    dataset_artifact: Path, contract: Path, execution_profile: Path | None
) -> tuple[Path, ...]:
    """The input files that an output destination must not alias."""

    files = [contract]
    if dataset_artifact != _STDIN:
        files.append(dataset_artifact)
    if execution_profile is not None:
        files.append(execution_profile)
    return tuple(files)


def capture_contract(path: Path) -> ValidationContract:
    try:
        contract_bytes = path.read_bytes()
    except OSError as error:
        raise ContractAccessFailure("Validation Contract could not be read.") from error
    if not contract_bytes:
        raise ContractAccessFailure("Validation Contract is empty.")
    return geodit_core.load_validation_contract(contract_bytes)


def capture_dataset_artifact(path: Path, resource_budget: ResourceBudget) -> bytes:
    # One byte past the source byte limit is enough for the core meter to reject an
    # oversized input without capturing all of it.
    read_limit = min(resource_budget.max_source_bytes + 1, sys.maxsize)
    try:
        if path == _STDIN:
            captured = _streams.binary_stdin().read(read_limit)
        else:
            with path.open("rb") as stream:
                captured = stream.read(read_limit)
    except OSError as error:
        raise DatasetArtifactAccessFailure("Dataset Artifact could not be read.") from error
    if not captured:
        raise DatasetArtifactAccessFailure("Dataset Artifact is empty.")
    return captured
