"""The only way to read a Dataset Artifact, so the engine validates exactly the bytes it hashed."""

from __future__ import annotations

from hashlib import sha256

from geolint_core import ResourceBudget, TechnicalFailure
from geolint_core._dataset import _Dataset
from geolint_core._dataset_artifact import geopackage, shapefile_zip
from geolint_core._dataset_artifact._adapter import _DatasetArtifactAdapter
from geolint_core._dataset_artifact._workload import enforce_limit
from geolint_core._execution import _ExecutionGuard

_ADAPTERS: tuple[_DatasetArtifactAdapter, ...] = (geopackage.ADAPTER, shapefile_zip.ADAPTER)


def read_dataset_artifact(
    source: bytes,
    resource_budget: ResourceBudget | None = None,
    *,
    guard: _ExecutionGuard | None = None,
) -> _Dataset:
    """Read one complete Dataset from exactly these bytes or raise a Technical Failure."""

    budget = resource_budget or ResourceBudget.phase01_local_v1()
    if guard is not None:
        guard.check()
    enforce_limit(len(source), budget.max_source_bytes, "source byte")
    adapter = next((adapter for adapter in _ADAPTERS if adapter.recognizes(source)), None)
    if adapter is None:
        raise TechnicalFailure(
            "unsupported_package_format",
            "Delivery Package content is not a supported format.",
        )
    layers = adapter.read(source, budget, guard)
    return _Dataset(
        format=adapter.format,
        content_sha256=f"sha256:{sha256(source).hexdigest()}",
        layers=layers,
    )
