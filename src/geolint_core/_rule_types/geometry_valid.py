from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated

from geolint_core._facts import _Fact, _FactKind, _layer_fact
from geolint_core._findings import _FeatureTarget
from geolint_core._rule_types._rule_type import _RuleFacts, _RuleType
from geolint_core._validation_contract._specification import _LayerName, _Rejection

if TYPE_CHECKING:
    from geolint_core._rule_types._run import _RuleRun


@dataclass(frozen=True)
class _GeometryValidConfiguration:
    layer: Annotated[
        str,
        _LayerName(
            missing=_Rejection("missing_required_field", "geometry_valid config is missing layer."),
            invalid=_Rejection("invalid_layer_name", "Rule layer must be non-empty text."),
        ),
    ]


def _facts(configuration: _GeometryValidConfiguration) -> _RuleFacts:
    layer = configuration.layer
    return _RuleFacts(
        requires=(_layer_fact(layer), _Fact(_FactKind.GEOMETRY_USABLE, (layer,))),
        produces=(_Fact(_FactKind.GEOMETRY_VALID, (layer,)),),
    )


def _repeated_selector(configuration: _GeometryValidConfiguration) -> tuple[str, ...]:
    return (configuration.layer,)


def _evaluate(run: _RuleRun, configuration: _GeometryValidConfiguration) -> None:
    layer = configuration.layer
    geometry_column = run.layers[layer].geometry
    if geometry_column is None:
        raise AssertionError("geometry_valid requires the geometry-usable fact")
    for feature_index in run.eligible_features(layer):
        state = geometry_column.states[feature_index]
        if state.is_valid is not False:
            continue
        run.emit(
            _FeatureTarget(layer, feature_index),
            f"Feature {feature_index} in layer '{layer}' has invalid geometry.",
            {
                "layer": layer,
                "reason": "invalid",
                "geometry_type": state.geometry_type,
                "has_z": state.has_z,
                "has_m": state.has_m,
            },
        )


RULE_TYPE = _RuleType(
    name="geometry_valid",
    configuration=_GeometryValidConfiguration,
    unknown_field=_Rejection("unknown_field", "geometry_valid config contains an unknown field."),
    facts=_facts,
    evaluate=_evaluate,
    repeated_selector=_repeated_selector,
)
