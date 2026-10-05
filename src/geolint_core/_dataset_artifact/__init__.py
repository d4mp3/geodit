"""The only way to read a Dataset Artifact, so the engine validates exactly the bytes it hashed."""

from __future__ import annotations

from hashlib import sha256

from geolint_core._dataset import _Dataset, _DatasetArtifactReadingError
from geolint_core._dataset_artifact import geopackage, shapefile_zip
from geolint_core._dataset_artifact._adapter import _DatasetArtifactAdapter
from geolint_core._execution_profile import ExecutionProfile, ResourceBudget
from geolint_core._metering import _Meter
from geolint_core._technical_failure import TechnicalFailure, unreadable_dataset_artifact

_ADAPTERS: tuple[_DatasetArtifactAdapter, ...] = (geopackage.ADAPTER, shapefile_zip.ADAPTER)


def read_dataset_artifact(source: bytes, resource_budget: ResourceBudget) -> _Dataset:
    """Read a Dataset Artifact on its own, within the default Execution Profile deadline."""

    meter = _Meter(resource_budget, ExecutionProfile.default().execution_control)
    return read_metered_dataset_artifact(source, meter)


def read_metered_dataset_artifact(source: bytes, meter: _Meter) -> _Dataset:
    """Read one complete Dataset from exactly these bytes or raise a Technical Failure."""

    meter.charge_source_bytes(len(source))
    adapter = next((adapter for adapter in _ADAPTERS if adapter.recognizes(source)), None)
    if adapter is None:
        raise TechnicalFailure(
            "unsupported_package_format",
            "Delivery Package content is not a supported format.",
        )
    try:
        layers = adapter.read(source, meter)
    except _DatasetArtifactReadingError as error:
        raise unreadable_dataset_artifact(error) from error
    return _Dataset(
        format=adapter.format,
        content_sha256=f"sha256:{sha256(source).hexdigest()}",
        layers=layers,
    )
