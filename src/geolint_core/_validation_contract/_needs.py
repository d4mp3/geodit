"""Contract-level needs a Rule Type declares, each with the diagnostic for an unmet need."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from math import isfinite

from geolint_core._validation_contract._specification import _Rejection


@dataclass(frozen=True, eq=False)
class _ContractNeed:
    path: str
    unmet: _Rejection
    # Receives the raw root mapping, so a need is judged even when the fields it reads
    # are themselves invalid.
    is_met: Callable[[Mapping[object, object]], bool]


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
    path="$.boundary",
    unmet=_Rejection(
        "missing_boundary",
        "Boundary is required by coordinate_range and within_boundary Rules.",
    ),
    is_met=_declares_boundary,
)
PROJECTED_METRIC_CRS = _ContractNeed(
    path="$.expected_crs",
    unmet=_Rejection(
        "invalid_endpoint_crs",
        "endpoint_near_feature requires a projected CRS with compatible known metre conversions.",
    ),
    is_met=_has_projected_metric_crs,
)
