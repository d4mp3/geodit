from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import TYPE_CHECKING, Annotated, cast

from geolint_core._facts import _coordinate_range_fact, _spatial_requirements
from geolint_core._findings import _FeatureTarget
from geolint_core._rule_types._configuration import _LayerName, _Rejection
from geolint_core._rule_types._rule_type import _ContractNeed, _RuleFacts, _RuleType

if TYPE_CHECKING:
    from geolint_core._rule_types._run import _RuleRun


@dataclass(frozen=True)
class _CoordinateRangeConfiguration:
    layer: Annotated[
        str,
        _LayerName(
            missing=_Rejection(
                "missing_required_field", "coordinate_range config is missing layer."
            ),
            invalid=_Rejection("invalid_layer_name", "Rule layer must be non-empty text."),
        ),
    ]


def _facts(configuration: _CoordinateRangeConfiguration) -> _RuleFacts:
    layer = configuration.layer
    return _RuleFacts(
        requires=_spatial_requirements(layer),
        produces=(_coordinate_range_fact(layer),),
    )


def _repeated_selector(configuration: _CoordinateRangeConfiguration) -> tuple[str, ...]:
    return (configuration.layer,)


def _evaluate(run: _RuleRun, configuration: _CoordinateRangeConfiguration) -> None:
    from shapely import from_wkb, get_coordinates
    from shapely.geometry.base import BaseGeometry

    layer = configuration.layer
    geometry_column = run.layers[layer].geometry
    if geometry_column is None:
        raise AssertionError("coordinate_range requires usable geometry")
    min_x, min_y, max_x, max_y = run.boundary.bbox
    for feature_index in run.eligible_features(layer):
        geometry = cast(BaseGeometry, from_wkb(geometry_column.values[feature_index]))
        out_of_range = next(
            (
                (float(x), float(y))
                for x, y in get_coordinates(geometry)
                if not (min_x <= x <= max_x and min_y <= y <= max_y)
            ),
            None,
        )
        if out_of_range is None:
            continue
        run.emit(
            _FeatureTarget(layer, feature_index),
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
    facts=_facts,
    evaluate=_evaluate,
    repeated_selector=_repeated_selector,
    needs=frozenset({_ContractNeed.BOUNDARY}),
)
