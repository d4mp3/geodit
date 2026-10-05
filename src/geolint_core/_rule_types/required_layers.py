from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated

from geolint_core._facts import _layer_fact
from geolint_core._findings import _LayerTarget
from geolint_core._rule_types._rule_type import _RuleFacts, _RuleType
from geolint_core._validation_contract._specification import _NameList, _Rejection

if TYPE_CHECKING:
    from geolint_core._rule_types._run import _RuleRun


@dataclass(frozen=True)
class _RequiredLayersConfiguration:
    layers: Annotated[
        tuple[str, ...],
        _NameList(
            missing=_Rejection(
                "missing_required_field", "required_layers config is missing layers."
            ),
            invalid=_Rejection(
                "invalid_rule_config", "required_layers layers must be a non-empty sequence."
            ),
            invalid_item=_Rejection(
                "invalid_layer_name", "required_layers layer names must be non-empty text."
            ),
            duplicate_item=_Rejection(
                "duplicate_layer_name", "required_layers layer names must be unique."
            ),
            checked_when_missing=False,
        ),
    ]


def _facts(configuration: _RequiredLayersConfiguration) -> _RuleFacts:
    return _RuleFacts(produces=tuple(_layer_fact(layer) for layer in configuration.layers))


def _evaluate(run: _RuleRun, configuration: _RequiredLayersConfiguration) -> None:
    for layer in configuration.layers:
        if layer not in run.layers:
            run.emit(_LayerTarget(layer), f"Required layer '{layer}' is missing.", {"layer": layer})


RULE_TYPE = _RuleType(
    name="required_layers",
    configuration=_RequiredLayersConfiguration,
    unknown_field=_Rejection("unknown_field", "required_layers config contains an unknown field."),
    facts=_facts,
    evaluate=_evaluate,
)
