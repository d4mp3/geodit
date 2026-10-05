"""The only way to read a Dataset Artifact, so the engine validates exactly the bytes it hashed.

Everything format-independent happens here, once, for every adapter; `_adapter` states
what an adapter supplies.
"""

from __future__ import annotations

from collections.abc import Sequence
from hashlib import sha256
from types import MappingProxyType

from geolint_core._dataset import _Dataset, _DatasetArtifactReadingError, _Layer
from geolint_core._dataset_artifact import geopackage, shapefile_zip
from geolint_core._dataset_artifact._adapter import (
    _DatasetArtifactAdapter,
    _OpenedDatasetArtifact,
)
from geolint_core._dataset_artifact._canonical import canonical_field, decoded_geometry_column
from geolint_core._execution_profile import ExecutionProfile, ResourceBudget
from geolint_core._metering import _Meter
from geolint_core._technical_failure import TechnicalFailure, unreadable_dataset_artifact

ADAPTERS: tuple[_DatasetArtifactAdapter, ...] = (geopackage.ADAPTER, shapefile_zip.ADAPTER)


def read_dataset_artifact(
    source: bytes,
    resource_budget: ResourceBudget,
    *,
    adapters: Sequence[_DatasetArtifactAdapter] = ADAPTERS,
) -> _Dataset:
    """Read a Dataset Artifact on its own, within the default Execution Profile deadline."""

    meter = _Meter(resource_budget, ExecutionProfile.default().execution_control)
    return read_metered_dataset_artifact(source, meter, adapters=adapters)


def read_metered_dataset_artifact(
    source: bytes,
    meter: _Meter,
    *,
    adapters: Sequence[_DatasetArtifactAdapter] = ADAPTERS,
) -> _Dataset:
    """Read one complete Dataset from exactly these bytes or raise a Technical Failure."""

    meter.charge_source_bytes(len(source))
    adapter = next((adapter for adapter in adapters if adapter.recognizes(source)), None)
    if adapter is None:
        raise TechnicalFailure(
            "unsupported_package_format",
            "Delivery Package content is not a supported format.",
        )
    try:
        with adapter.open(source, meter) as artifact:
            layers = _read_layers(artifact, meter)
    except _DatasetArtifactReadingError as error:
        raise unreadable_dataset_artifact(error, adapter.name) from error
    return _Dataset(
        format=adapter.format,
        content_sha256=f"sha256:{sha256(source).hexdigest()}",
        layers=layers,
    )


def _read_layers(artifact: _OpenedDatasetArtifact, meter: _Meter) -> tuple[_Layer, ...]:
    layer_names = tuple(artifact.layer_names())
    meter.charge_layer_count(len(layer_names))
    _reject_ambiguous_names(layer_names)
    # Every Layer's declared counts are charged before any Layer is read, so a later
    # Layer over a limit fails before an earlier Layer's data is materialised.
    declared_counts: list[tuple[int, int]] = []
    for layer_name in layer_names:
        declared = artifact.declared_counts(layer_name)
        # A Layer that cannot declare its feature count cannot be metered.
        if declared.features is None or declared.features < 0:
            raise _DatasetArtifactReadingError()
        meter.charge_layer(fields=declared.fields, features=declared.features)
        declared_counts.append((declared.fields, declared.features))
    return tuple(
        _read_layer(artifact, layer_name, fields, features, meter)
        for layer_name, (fields, features) in zip(layer_names, declared_counts, strict=True)
    )


def _read_layer(
    artifact: _OpenedDatasetArtifact,
    layer_name: str,
    declared_fields: int,
    declared_features: int,
    meter: _Meter,
) -> _Layer:
    raw_columns = artifact.read_columns(layer_name)
    feature_count = raw_columns.feature_count
    # The declared counts are what the meter charged, so a Layer holding more would
    # escape its limits.
    if feature_count > declared_features or len(raw_columns.columns) > declared_fields:
        raise _DatasetArtifactReadingError()
    _reject_ambiguous_names([column.name for column in raw_columns.columns])
    fields = []
    for column in raw_columns.columns:
        meter.charge_work()
        fields.append(canonical_field(column, feature_count, meter))
    return _Layer(
        name=layer_name,
        fields=MappingProxyType({field.name: field for field in fields}),
        feature_count=feature_count,
        geometry=decoded_geometry_column(artifact.read_geometry(layer_name), meter),
    )


def _reject_ambiguous_names(names: Sequence[str]) -> None:
    # Rules look Layers and fields up by name, and SQLite names ignore case.
    if len({name.casefold() for name in names}) != len(names):
        raise _DatasetArtifactReadingError()
