"""Contract values a Rule Type reads, each with the diagnostic for a contract lacking it."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from math import isfinite

from geolint_core._validation_contract._specification import _Rejection


@dataclass(frozen=True)
class _Condition:
    unmet: _Rejection
    # Receives the raw root mapping, so a need is judged even when the fields it reads
    # are themselves invalid.
    is_met: Callable[[Mapping[object, object]], bool]


@dataclass(frozen=True, eq=False)
class _ContractNeed:
    name: str
    path: str
    # None for a value the contract schema already requires, which every checked
    # contract therefore supplies.
    condition: _Condition | None = None

    def unmet_by(self, document: Mapping[object, object]) -> _Rejection | None:
        if self.condition is None or self.condition.is_met(document):
            return None
        return self.condition.unmet


def _declares_boundary(document: Mapping[object, object]) -> bool:
    return "boundary" in document


def _has_projected_metric_crs(document: Mapping[object, object]) -> bool:
    expected_crs = document.get("expected_crs")
    # A non-text expected_crs is reported by the contract schema alone.
    if not isinstance(expected_crs, str):
        return True
    # pyproj is imported only for a Validation Contract that declares this need.
    from pyproj import CRS
    from pyproj.exceptions import CRSError

    try:
        crs = CRS.from_user_input(expected_crs)
        axes = crs.axis_info[:2]
        conversions = [axis.unit_conversion_factor for axis in axes]
        return (
            crs.is_projected
            and len(axes) == 2
            and all(
                isinstance(conversion, int | float) and isfinite(conversion) and conversion > 0
                for conversion in conversions
            )
            and conversions[0] == conversions[1]
        )
    except CRSError:
        return False


BOUNDARY = _ContractNeed(
    name="Boundary",
    path="$.boundary",
    condition=_Condition(
        _Rejection(
            "missing_boundary",
            "Boundary is required by coordinate_range and within_boundary Rules.",
        ),
        _declares_boundary,
    ),
)
EXPECTED_CRS = _ContractNeed(name="expected CRS", path="$.expected_crs")
PROJECTED_METRIC_CRS = _ContractNeed(
    name="projected metric expected CRS",
    path="$.expected_crs",
    condition=_Condition(
        _Rejection(
            "invalid_endpoint_crs",
            "endpoint_near_feature requires a projected CRS with compatible known metre "
            "conversions.",
        ),
        _has_projected_metric_crs,
    ),
)
