from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated

from geolint_core._facts import _field_fact, _layer_fact
from geolint_core._findings import _FieldTarget
from geolint_core._rule_types._configuration import _Choice, _FieldName, _LayerName, _Rejection
from geolint_core._rule_types._rule_type import _RuleFacts, _RuleType

if TYPE_CHECKING:
    from geolint_core._rule_types._run import _RuleRun

_LOGICAL_FIELD_TYPES = {
    "boolean": frozenset({("OFTInteger", "OFSTBoolean")}),
    "integer": frozenset(
        {
            ("OFTInteger", "OFSTNone"),
            ("OFTInteger", "OFSTInt16"),
            ("OFTInteger64", "OFSTNone"),
        }
    ),
    "real": frozenset(
        {
            ("OFTReal", "OFSTNone"),
            ("OFTReal", "OFSTFloat32"),
        }
    ),
    "string": frozenset(
        {
            ("OFTString", "OFSTNone"),
            ("OFTWideString", "OFSTNone"),
        }
    ),
    "date": frozenset({("OFTDate", "OFSTNone")}),
    "time": frozenset({("OFTTime", "OFSTNone")}),
    "datetime": frozenset({("OFTDateTime", "OFSTNone")}),
    "binary": frozenset({("OFTBinary", "OFSTNone")}),
}


@dataclass(frozen=True)
class _FieldTypesConfiguration:
    layer: Annotated[
        str,
        _LayerName(
            missing=_Rejection("missing_required_field", "field_types config is missing layer."),
            invalid=_Rejection("invalid_layer_name", "Rule layer must be non-empty text."),
        ),
    ]
    field: Annotated[
        str,
        _FieldName(
            missing=_Rejection("missing_required_field", "field_types config is missing field."),
            invalid=_Rejection("invalid_field_name", "Rule field must be non-empty text."),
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
            choices=frozenset(_LOGICAL_FIELD_TYPES),
        ),
    ]


def _facts(configuration: _FieldTypesConfiguration) -> _RuleFacts:
    return _RuleFacts(
        requires=(
            _layer_fact(configuration.layer),
            _field_fact(configuration.layer, configuration.field),
        )
    )


def _repeated_selector(configuration: _FieldTypesConfiguration) -> tuple[str, ...]:
    return (configuration.layer, configuration.field)


def _evaluate(run: _RuleRun, configuration: _FieldTypesConfiguration) -> None:
    layer, field_name, expected_type = (
        configuration.layer,
        configuration.field,
        configuration.expected_type,
    )
    field = next(field for field in run.layers[layer].fields if field.name == field_name)
    if (field.ogr_type, field.ogr_subtype) in _LOGICAL_FIELD_TYPES[expected_type]:
        return
    run.emit(
        _FieldTarget(layer, field_name),
        (
            f"Field '{field_name}' in layer '{layer}' has source type "
            f"'{field.ogr_type}/{field.ogr_subtype}', not "
            f"expected logical type '{expected_type}'."
        ),
        {
            "layer": layer,
            "field": field_name,
            "expected_type": expected_type,
            "actual_ogr_type": field.ogr_type,
            "actual_ogr_subtype": field.ogr_subtype,
        },
    )


RULE_TYPE = _RuleType(
    name="field_types",
    configuration=_FieldTypesConfiguration,
    unknown_field=_Rejection("unknown_field", "field_types config contains an unknown field."),
    facts=_facts,
    evaluate=_evaluate,
    repeated_selector=_repeated_selector,
)
