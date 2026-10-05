"""Two Layers whose workload sits exactly at known ResourceBudget limits."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

from shapely.geometry import LineString

from geolint_core import TechnicalFailure
from support.dataset_artifacts import Layer

type LimitFacts = tuple[str, str, Mapping[str, object]]


def over_limit(limit: str, configured_value: float) -> LimitFacts:
    """The facts of a run that exceeded this ResourceBudget or Execution Control field."""

    return (
        "validation_work_limit_exceeded"
        if limit != "max_elapsed_seconds"
        else "validation_deadline_exceeded",
        "limit_exceeded",
        {"limit": limit, "configured_value": configured_value},
    )


def limit_facts(failure: TechnicalFailure) -> LimitFacts:
    return (failure.code, failure.category, failure.details)


def _layer(name: str) -> Layer:
    return Layer(
        name,
        {"name": ["é", "é"], "sequence": [1, 2]},
        [LineString([(0, 0), (1, 1), (2, 2)]), LineString([(3, 3), (4, 4), (5, 5)])],
        geometry_type="LineString",
    )


WORKLOAD_LAYERS = (_layer("first"), _layer("second"))
# Exactly the workload of WORKLOAD_LAYERS; "é" is two UTF-8 bytes.
WORKLOAD_AT_LIMITS: Mapping[str, int] = MappingProxyType(
    {
        "max_layers": 2,
        "max_fields_per_layer": 2,
        "max_features_per_layer": 2,
        "max_total_features": 4,
        "max_coordinates_per_feature": 3,
        "max_total_coordinates": 12,
        "max_variable_width_value_bytes": 2,
        "max_total_variable_width_bytes": 8,
    }
)
