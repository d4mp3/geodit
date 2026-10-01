from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import TYPE_CHECKING, Annotated, cast

from geolint_core import TechnicalFailure
from geolint_core._facts import _coordinate_range_fact, _spatial_requirements
from geolint_core._findings import _FeatureTarget
from geolint_core._rule_types._configuration import _LayerName, _Rejection
from geolint_core._rule_types._rule_type import _ContractNeed, _RuleFacts, _RuleType

if TYPE_CHECKING:
    from geolint_core._rule_types._run import _RuleRun


@dataclass(frozen=True)
class _WithinBoundaryConfiguration:
    layer: Annotated[
        str,
        _LayerName(
            missing=_Rejection(
                "missing_required_field", "within_boundary config is missing layer."
            ),
            invalid=_Rejection("invalid_layer_name", "Rule layer must be non-empty text."),
        ),
    ]


def _facts(configuration: _WithinBoundaryConfiguration) -> _RuleFacts:
    layer = configuration.layer
    return _RuleFacts(
        requires=_spatial_requirements(layer),
        optional_requires=(_coordinate_range_fact(layer),),
    )


def _repeated_selector(configuration: _WithinBoundaryConfiguration) -> tuple[str, ...]:
    return (configuration.layer,)


def _evaluate(run: _RuleRun, configuration: _WithinBoundaryConfiguration) -> None:
    from shapely import from_wkb
    from shapely.errors import ShapelyError
    from shapely.geometry.base import BaseGeometry

    layer = configuration.layer
    geometry_column = run.layers[layer].geometry
    if geometry_column is None:
        raise AssertionError("within_boundary requires usable geometry")
    boundary = run.boundary
    for feature_index in run.eligible_features(layer):
        geometry = cast(BaseGeometry, from_wkb(geometry_column.values[feature_index]))
        try:
            covered = boundary.geometry.covers(geometry)
        except ShapelyError as error:
            raise TechnicalFailure(
                "validation_engine_failed",
                "The validation engine could not evaluate Boundary containment.",
            ) from error
        if covered:
            continue
        diagnostic_point: tuple[float, float] | None = None
        try:
            outside = geometry.difference(boundary.geometry)
            if not outside.is_empty:
                point = outside.representative_point()
                if isfinite(point.x) and isfinite(point.y):
                    diagnostic_point = (point.x, point.y)
        except ShapelyError:
            # The diagnostic point only locates the Finding; failing to derive it must not
            # fail a containment result that is already decided.
            pass
        run.emit(
            _FeatureTarget(layer, feature_index),
            f"Feature {feature_index} in layer '{layer}' extends outside the Boundary.",
            {"layer": layer, "reason": "outside_boundary"},
            diagnostic_point,
        )


RULE_TYPE = _RuleType(
    name="within_boundary",
    configuration=_WithinBoundaryConfiguration,
    unknown_field=_Rejection("unknown_field", "within_boundary config contains an unknown field."),
    facts=_facts,
    evaluate=_evaluate,
    repeated_selector=_repeated_selector,
    needs=frozenset({_ContractNeed.BOUNDARY}),
)
