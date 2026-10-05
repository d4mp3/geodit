from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated

from geolint_core._facts import _FactKind
from geolint_core._rule_types._rule_type import _FactKinds, _RuleType
from geolint_core._validation_contract._specification import (
    _FieldRole,
    _LayerRole,
    _Name,
    _NameList,
    _Rejection,
)
from geolint_core._validation_result import FieldTarget

if TYPE_CHECKING:
    from geolint_core._rule_types._run import _RuleRun


@dataclass(frozen=True)
class _RequiredColumnsConfiguration:
    layer: Annotated[
        str,
        _Name(
            missing=_Rejection(
                "missing_required_field", "required_columns config is missing layer."
            ),
            invalid=_Rejection("invalid_layer_name", "Rule layer must be non-empty text."),
            role=_LayerRole(target=False),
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
            role=_FieldRole(layer="layer", target=False),
        ),
    ]


def _evaluate(run: _RuleRun, configuration: _RequiredColumnsConfiguration) -> None:
    layer = configuration.layer
    available_fields = run.layers[layer].fields
    for column in configuration.columns:
        if column not in available_fields:
            run.emit(
                FieldTarget(layer, column),
                f"Required column '{column}' is missing from layer '{layer}'.",
                {"layer": layer, "field": column},
            )


RULE_TYPE = _RuleType(
    name="required_columns",
    configuration=_RequiredColumnsConfiguration,
    unknown_field=_Rejection("unknown_field", "required_columns config contains an unknown field."),
    evaluate=_evaluate,
    fact_kinds=_FactKinds(produces=(_FactKind.FIELD_PRESENT,)),
)
