from __future__ import annotations

from dataclasses import dataclass

from geolint_core import ResourceBudget, TechnicalFailure
from geolint_core._dataset import _Field, _LogicalType
from geolint_core._execution import _ExecutionGuard

_VARIABLE_WIDTH_TYPES = frozenset(
    {_LogicalType.STRING, _LogicalType.JSON, _LogicalType.UUID, _LogicalType.BINARY}
)


@dataclass
class _WorkloadConsumption:
    budget: ResourceBudget
    guard: _ExecutionGuard | None = None
    total_layers: int = 0
    total_features: int = 0
    total_coordinates: int = 0
    total_variable_width_bytes: int = 0

    def consume_layer(self, *, field_count: int, feature_count: int) -> None:
        if self.guard is not None:
            self.guard.check()
        self.total_layers += 1
        enforce_limit(self.total_layers, self.budget.max_layers, "layer")
        enforce_limit(field_count, self.budget.max_fields_per_layer, "fields per layer")
        enforce_limit(feature_count, self.budget.max_features_per_layer, "features per layer")
        self.total_features += feature_count
        enforce_limit(self.total_features, self.budget.max_total_features, "total features")

    def consume_coordinates(self, coordinate_count: int) -> None:
        if self.guard is not None:
            self.guard.check()
        enforce_limit(
            coordinate_count,
            self.budget.max_coordinates_per_feature,
            "coordinates per feature",
        )
        self.total_coordinates += coordinate_count
        enforce_limit(
            self.total_coordinates,
            self.budget.max_total_coordinates,
            "total coordinates",
        )

    def consume_variable_width_values(self, field: _Field) -> None:
        if field.logical_type not in _VARIABLE_WIDTH_TYPES or field.values is None:
            return
        for value, is_null in zip(field.values, field.nulls, strict=True):
            if is_null:
                continue
            self._consume_variable_width_value(
                len(value.encode("utf-8")) if isinstance(value, str) else len(value)
            )

    def _consume_variable_width_value(self, value_bytes: int) -> None:
        if self.guard is not None:
            self.guard.check()
        enforce_limit(
            value_bytes,
            self.budget.max_variable_width_value_bytes,
            "bytes per variable-width value",
        )
        self.total_variable_width_bytes += value_bytes
        enforce_limit(
            self.total_variable_width_bytes,
            self.budget.max_total_variable_width_bytes,
            "total variable-width bytes",
        )


def enforce_limit(actual: int, limit: int, workload: str) -> None:
    if actual > limit:
        raise TechnicalFailure(
            "validation_work_limit_exceeded",
            f"Delivery Package exceeds the configured {workload} limit.",
        )
