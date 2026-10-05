from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import TYPE_CHECKING, Annotated

from geolint_core._facts import _SPATIAL_REQUIREMENTS, _FactKind
from geolint_core._findings import _FeatureTarget
from geolint_core._rule_types._rule_type import _FactKinds, _RuleType
from geolint_core._technical_failure import TechnicalFailure
from geolint_core._validation_contract._needs import BOUNDARY
from geolint_core._validation_contract._specification import _LayerRole, _Name, _Rejection

if TYPE_CHECKING:
    from geolint_core._rule_types._run import _RuleRun


@dataclass(frozen=True)
class _WithinBoundaryConfiguration:
    layer: Annotated[
        str,
        _Name(
            missing=_Rejection(
                "missing_required_field", "within_boundary config is missing layer."
            ),
            invalid=_Rejection("invalid_layer_name", "Rule layer must be non-empty text."),
            role=_LayerRole(target=True),
        ),
    ]


def _evaluate(run: _RuleRun, configuration: _WithinBoundaryConfiguration) -> None:
    from shapely.errors import ShapelyError

    layer = configuration.layer
    geometry_column = run.geometry(layer)
    boundary = run.boundary
    for feature_index in run.eligible_features(layer):
        geometry = geometry_column.geometry(feature_index)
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
    evaluate=_evaluate,
    fact_kinds=_FactKinds(
        requires=_SPATIAL_REQUIREMENTS, optional_requires=(_FactKind.COORDINATE_IN_RANGE,)
    ),
    needs=frozenset({BOUNDARY}),
)
