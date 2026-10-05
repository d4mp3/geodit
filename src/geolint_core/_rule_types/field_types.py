from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated

from geolint_core._dataset import _LogicalType
from geolint_core._rule_types._rule_type import _RuleType
from geolint_core._validation_contract._specification import (
    _Choice,
    _FieldRole,
    _LayerRole,
    _Name,
    _Rejection,
)
from geolint_core._validation_result import FieldTarget

if TYPE_CHECKING:
    from geolint_core._rule_types._run import _RuleRun

# The expected-type vocabulary of contract schema version 1 predates the JSON and UUID
# logical types, so such fields fail `string`.
_EXPECTED_TYPES = frozenset[str](_LogicalType) - {_LogicalType.JSON, _LogicalType.UUID}


@dataclass(frozen=True)
class _FieldTypesConfiguration:
    layer: Annotated[
        str,
        _Name(
            missing=_Rejection("missing_required_field", "field_types config is missing layer."),
            invalid=_Rejection("invalid_layer_name", "Rule layer must be non-empty text."),
            role=_LayerRole(target=True),
        ),
    ]
    field: Annotated[
        str,
        _Name(
            missing=_Rejection("missing_required_field", "field_types config is missing field."),
            invalid=_Rejection("invalid_field_name", "Rule field must be non-empty text."),
            role=_FieldRole(layer="layer", target=True),
        ),
    ]
    expected_type: Annotated[
        str,
        _Choice(
            missing=_Rejection(
                "missing_required_field", "field_types config is missing expected_type."
            ),
            invalid=_Rejection(
                "invalid_expected_type",
                "field_types expected_type must be a schema-v1 logical scalar type.",
            ),
            choices=_EXPECTED_TYPES,
        ),
    ]


def _evaluate(run: _RuleRun, configuration: _FieldTypesConfiguration) -> None:
    layer, field_name, expected_type = (
        configuration.layer,
        configuration.field,
        configuration.expected_type,
    )
    field = run.layers[layer].fields[field_name]
    if field.logical_type == expected_type:
        return
    run.emit(
        FieldTarget(layer, field_name),
        (
            f"Field '{field_name}' in layer '{layer}' has source type "
            f"'{field.source_type}', not expected logical type '{expected_type}'."
        ),
        {
            "layer": layer,
            "field": field_name,
            "expected_type": expected_type,
            "actual_type": None if field.logical_type is None else str(field.logical_type),
            "actual_source_type": field.source_type,
        },
    )


RULE_TYPE = _RuleType(
    name="field_types",
    configuration=_FieldTypesConfiguration,
    unknown_field=_Rejection("unknown_field", "field_types config contains an unknown field."),
    evaluate=_evaluate,
)
