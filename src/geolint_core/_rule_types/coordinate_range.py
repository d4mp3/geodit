from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import TYPE_CHECKING, Annotated

from geolint_core._facts import _SPATIAL_REQUIREMENTS, _FactKind
from geolint_core._rule_types._rule_type import _FactKinds, _RuleType
from geolint_core._validation_contract._needs import BOUNDARY
from geolint_core._validation_contract._specification import _LayerRole, _Name, _Rejection
from geolint_core._validation_result import FeatureTarget

if TYPE_CHECKING:
    from geolint_core._rule_types._run import _RuleRun


@dataclass(frozen=True)
class _CoordinateRangeConfiguration:
    layer: Annotated[
        str,
        _Name(
            missing=_Rejection(
                "missing_required_field", "coordinate_range config is missing layer."
            ),
            invalid=_Rejection("invalid_layer_name", "Rule layer must be non-empty text."),
            role=_LayerRole(target=True),
        ),
    ]


def _evaluate(run: _RuleRun, configuration: _CoordinateRangeConfiguration) -> None:
    from shapely import get_coordinates

    layer = configuration.layer
    geometry_column = run.geometry(layer)
    min_x, min_y, max_x, max_y = run.boundary.bbox
    for feature_index in run.eligible_features(layer):
        out_of_range = next(
            (
                (float(x), float(y))
                for x, y in get_coordinates(geometry_column.geometry(feature_index))
                if not (min_x <= x <= max_x and min_y <= y <= max_y)
            ),
            None,
        )
        if out_of_range is None:
            continue
        run.emit(
            FeatureTarget(layer, feature_index),
            (
                f"Feature {feature_index} in layer '{layer}' has coordinates "
                "outside the Boundary BBOX."
            ),
            {"layer": layer, "reason": "out_of_range"},
            out_of_range if all(isfinite(value) for value in out_of_range) else None,
        )


RULE_TYPE = _RuleType(
    name="coordinate_range",
    configuration=_CoordinateRangeConfiguration,
    unknown_field=_Rejection("unknown_field", "coordinate_range config contains an unknown field."),
    evaluate=_evaluate,
    fact_kinds=_FactKinds(
        requires=_SPATIAL_REQUIREMENTS, produces=(_FactKind.COORDINATE_IN_RANGE,)
    ),
    needs=frozenset({BOUNDARY}),
)
