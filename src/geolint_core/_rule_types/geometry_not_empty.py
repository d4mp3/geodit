from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated

from geolint_core._facts import _Fact, _FactKind, _layer_fact
from geolint_core._findings import _FeatureTarget, _LayerTarget
from geolint_core._rule_types._configuration import _LayerName, _Rejection
from geolint_core._rule_types._rule_type import _RuleFacts, _RuleType

if TYPE_CHECKING:
    from geolint_core._rule_types._run import _RuleRun


@dataclass(frozen=True)
class _GeometryNotEmptyConfiguration:
    layer: Annotated[
        str,
        _LayerName(
            missing=_Rejection(
                "missing_required_field", "geometry_not_empty config is missing layer."
            ),
            invalid=_Rejection("invalid_layer_name", "Rule layer must be non-empty text."),
        ),
    ]


def _facts(configuration: _GeometryNotEmptyConfiguration) -> _RuleFacts:
    layer = configuration.layer
    return _RuleFacts(
        requires=(_layer_fact(layer),),
        produces=(_Fact(_FactKind.GEOMETRY_USABLE, (layer,)),),
    )


def _repeated_selector(configuration: _GeometryNotEmptyConfiguration) -> tuple[str, ...]:
    return (configuration.layer,)


def _evaluate(run: _RuleRun, configuration: _GeometryNotEmptyConfiguration) -> None:
    layer = configuration.layer
    dataset_layer = run.layers[layer]
    geometry_column = dataset_layer.geometry
    if geometry_column is None:
        run.emit(
            _LayerTarget(layer),
            f"Layer '{layer}' has no geometry column.",
            {"layer": layer, "reason": "missing_geometry_column"},
        )
        return

    # Eligible features are counted from the Layer, while every Rule downstream of the
    # geometry-usable fact indexes geometry states by feature, so both must line up here.
    if len(geometry_column.states) != dataset_layer.feature_count:
        raise AssertionError("geometry states must cover every feature of the Layer")
    for feature_index in run.eligible_features(layer):
        state = geometry_column.states[feature_index]
        if state.is_null:
            reason = "null"
        elif state.is_empty:
            reason = "empty"
        else:
            continue
        run.emit(
            _FeatureTarget(layer, feature_index),
            f"Feature {feature_index} in layer '{layer}' has {reason} geometry.",
            {"layer": layer, "reason": reason},
        )


RULE_TYPE = _RuleType(
    name="geometry_not_empty",
    configuration=_GeometryNotEmptyConfiguration,
    unknown_field=_Rejection(
        "unknown_field", "geometry_not_empty config contains an unknown field."
    ),
    facts=_facts,
    evaluate=_evaluate,
    repeated_selector=_repeated_selector,
)
