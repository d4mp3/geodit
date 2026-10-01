from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated

from geolint_core._facts import _field_fact, _layer_fact
from geolint_core._findings import _FieldTarget
from geolint_core._rule_types._configuration import _LayerName, _NameList, _Rejection
from geolint_core._rule_types._rule_type import _RuleFacts, _RuleType

if TYPE_CHECKING:
    from geolint_core._rule_types._run import _RuleRun


@dataclass(frozen=True)
class _RequiredColumnsConfiguration:
    layer: Annotated[
        str,
        _LayerName(
            missing=_Rejection(
                "missing_required_field", "required_columns config is missing layer."
            ),
            invalid=_Rejection("invalid_layer_name", "Rule layer must be non-empty text."),
        ),
    ]
    columns: Annotated[
        tuple[str, ...],
        _NameList(
            missing=_Rejection(
                "missing_required_field", "required_columns config is missing columns."
            ),
            invalid=_Rejection(
                "invalid_rule_config", "required_columns columns must be a non-empty sequence."
            ),
            invalid_item=_Rejection("invalid_column_name", "Rule column must be non-empty text."),
            duplicate_item=_Rejection("duplicate_column_name", "Rule column names must be unique."),
        ),
    ]


def _facts(configuration: _RequiredColumnsConfiguration) -> _RuleFacts:
    layer = configuration.layer
    return _RuleFacts(
        requires=(_layer_fact(layer),),
        produces=tuple(_field_fact(layer, column) for column in configuration.columns),
    )


def _evaluate(run: _RuleRun, configuration: _RequiredColumnsConfiguration) -> None:
    layer = configuration.layer
    available_fields = {field.name for field in run.layers[layer].fields}
    for column in configuration.columns:
        if column not in available_fields:
            run.emit(
                _FieldTarget(layer, column),
                f"Required column '{column}' is missing from layer '{layer}'.",
                {"layer": layer, "field": column},
            )


RULE_TYPE = _RuleType(
    name="required_columns",
    configuration=_RequiredColumnsConfiguration,
    unknown_field=_Rejection("unknown_field", "required_columns config contains an unknown field."),
    facts=_facts,
    evaluate=_evaluate,
)
