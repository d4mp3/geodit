from __future__ import annotations

from dataclasses import dataclass, fields
from math import isfinite
from typing import Protocol

from geolint_core._errors import InvalidValidationRequestError

_PER_ITEM_TOTALS = (
    ("max_features_per_layer", "max_total_features"),
    ("max_coordinates_per_feature", "max_total_coordinates"),
    ("max_variable_width_value_bytes", "max_total_variable_width_bytes"),
    ("max_spatial_candidate_pairs_per_rule", "max_total_spatial_candidate_pairs"),
)


class CancellationToken(Protocol):
    """Cooperative cancellation signal accepted by the public core boundary."""

    def is_cancelled(self) -> bool:
        """Return whether validation should stop cooperatively."""


@dataclass(frozen=True)
class ResourceBudget:
    """Finite per-call validation resource limits."""

    max_source_bytes: int
    max_archive_entries: int
    max_archive_uncompressed_bytes: int
    max_layers: int
    max_fields_per_layer: int
    max_features_per_layer: int
    max_total_features: int
    max_coordinates_per_feature: int
    max_total_coordinates: int
    max_variable_width_value_bytes: int
    max_total_variable_width_bytes: int
    max_findings: int
    max_spatial_candidate_pairs_per_rule: int
    max_total_spatial_candidate_pairs: int

    def __post_init__(self) -> None:
        for limit in fields(self):
            value = getattr(self, limit.name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise InvalidValidationRequestError(
                    "invalid_resource_budget",
                    "Resource Budget values must be positive finite integers.",
                    details={"field": limit.name, "value": value},
                )
        for per_item, total in _PER_ITEM_TOTALS:
            value, total_value = getattr(self, per_item), getattr(self, total)
            if value > total_value:
                raise InvalidValidationRequestError(
                    "inconsistent_resource_budget",
                    "Resource Budget per-item limits must not exceed their totals.",
                    details={
                        "field": per_item,
                        "value": value,
                        "total_field": total,
                        "total_value": total_value,
                    },
                )

    @classmethod
    def phase01_local_v1(cls) -> ResourceBudget:
        """Return the immutable built-in Phase 01 local execution budget."""

        return cls(
            max_source_bytes=157_286_400,
            max_archive_entries=256,
            max_archive_uncompressed_bytes=629_145_600,
            max_layers=32,
            max_fields_per_layer=128,
            max_features_per_layer=500_000,
            max_total_features=1_000_000,
            max_coordinates_per_feature=250_000,
            max_total_coordinates=10_000_000,
            max_variable_width_value_bytes=1_048_576,
            max_total_variable_width_bytes=268_435_456,
            max_findings=100_000,
            max_spatial_candidate_pairs_per_rule=2_000_000,
            max_total_spatial_candidate_pairs=5_000_000,
        )


@dataclass(frozen=True)
class ExecutionControl:
    """Finite cooperative execution controls for one validation call."""

    max_elapsed_seconds: float
    cancellation_token: CancellationToken | None = None

    def __post_init__(self) -> None:
        if (
            isinstance(self.max_elapsed_seconds, bool)
            or not isinstance(self.max_elapsed_seconds, int | float)
            or not isfinite(self.max_elapsed_seconds)
            or self.max_elapsed_seconds <= 0
        ):
            raise InvalidValidationRequestError(
                "invalid_execution_control",
                "Execution Control max_elapsed_seconds must be a positive finite number.",
                details={"field": "max_elapsed_seconds", "value": self.max_elapsed_seconds},
            )
        if self.cancellation_token is not None and not callable(
            getattr(self.cancellation_token, "is_cancelled", None)
        ):
            raise InvalidValidationRequestError(
                "invalid_execution_control",
                "Execution Control cancellation_token must expose is_cancelled().",
                details={"field": "cancellation_token"},
            )


@dataclass(frozen=True)
class ExecutionProfile:
    """Execution tuning for Validation Runs: a Resource Budget and Execution Control."""

    resource_budget: ResourceBudget
    execution_control: ExecutionControl

    @classmethod
    def default(cls) -> ExecutionProfile:
        """Return the built-in Phase 01 local budget with a 600-second deadline."""

        return cls(ResourceBudget.phase01_local_v1(), ExecutionControl(max_elapsed_seconds=600.0))
