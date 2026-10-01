from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from math import isfinite
from typing import TYPE_CHECKING, Annotated, SupportsFloat, SupportsInt, cast

from geolint_core import TechnicalFailure
from geolint_core._facts import _field_fact, _layer_fact
from geolint_core._findings import _FeatureTarget
from geolint_core._rule_types._configuration import _Choice, _FieldName, _LayerName, _Rejection
from geolint_core._rule_types._rule_type import _RuleFacts, _RuleType

if TYPE_CHECKING:
    from pyproj import Transformer

    from geolint_core._ingestion import _FieldSnapshot, _LayerSnapshot
    from geolint_core._rule_types._run import _RuleRun

_OBSERVED_VALUE_DISPLAY_BYTES = 512


@dataclass(frozen=True)
class _UniqueValuesConfiguration:
    layer: Annotated[
        str,
        _LayerName(
            missing=_Rejection("missing_required_field", "unique_values config is missing layer."),
            invalid=_Rejection("invalid_layer_name", "Rule layer must be non-empty text."),
        ),
    ]
    field: Annotated[
        str,
        _FieldName(
            missing=_Rejection("missing_required_field", "unique_values config is missing field."),
            invalid=_Rejection("invalid_field_name", "Rule field must be non-empty text."),
        ),
    ]
    null_policy: Annotated[
        str,
        _Choice(
            missing=_Rejection(
                "missing_required_field", "unique_values config is missing null_policy."
            ),
            invalid=_Rejection(
                "invalid_null_policy", "unique_values null_policy must be reject or ignore."
            ),
            choices=frozenset({"reject", "ignore"}),
        ),
    ]


@dataclass(frozen=True)
class _ObservedValue:
    canonical_bytes: bytes
    value_type: str
    display: str
    truncated: bool

    @property
    def is_null(self) -> bool:
        return self.value_type == "null"

    def as_details(self) -> dict[str, object]:
        return {
            "type": self.value_type,
            "display": self.display,
            "truncated": self.truncated,
            "byte_length": len(self.canonical_bytes),
            "sha256": f"sha256:{sha256(self.canonical_bytes).hexdigest()}",
        }


def _facts(configuration: _UniqueValuesConfiguration) -> _RuleFacts:
    return _RuleFacts(
        requires=(
            _layer_fact(configuration.layer),
            _field_fact(configuration.layer, configuration.field),
        )
    )


def _repeated_selector(configuration: _UniqueValuesConfiguration) -> tuple[str, ...]:
    return (configuration.layer, configuration.field)


def _evaluate(run: _RuleRun, configuration: _UniqueValuesConfiguration) -> None:
    layer, field_name = configuration.layer, configuration.field
    snapshot = run.layers[layer]
    field = next(field for field in snapshot.fields if field.name == field_name)
    diagnostic_transformer = _diagnostic_transformer(snapshot, run.expected_crs)

    value_members: dict[bytes, list[tuple[int, _ObservedValue]]] = {}
    reported_values: dict[int, _ObservedValue] = {}
    for feature_index in run.eligible_features(layer):
        observed_value = _observed_source_value(field, field.values[feature_index])
        if observed_value is None:
            if configuration.null_policy == "reject":
                reported_values[feature_index] = _observed_null()
            continue
        value_members.setdefault(observed_value.canonical_bytes, []).append(
            (feature_index, observed_value)
        )
    reported_values.update(
        member for members in value_members.values() if len(members) > 1 for member in members
    )

    # Walking the eligible features again emits in source feature order while keeping each
    # step cancellable through the run.
    for feature_index in run.eligible_features(layer):
        reported_value = reported_values.get(feature_index)
        if reported_value is None:
            continue
        message = (
            f"Field '{field_name}' in layer '{layer}' contains a rejected null value."
            if reported_value.is_null
            else f"Field '{field_name}' in layer '{layer}' contains a duplicate value."
        )
        run.emit(
            _FeatureTarget(layer, feature_index),
            message,
            {
                "layer": layer,
                "field": field_name,
                "observed_value": reported_value.as_details(),
            },
            _safe_representative_point(
                snapshot,
                feature_index,
                transformer=diagnostic_transformer,
            ),
            # Result schema version 1 orders these feature Findings by their field too.
            sort_key=(
                layer.encode("utf-8"),
                field_name.encode("utf-8"),
                feature_index.to_bytes(8, "big"),
            ),
        )


def _observed_source_value(
    field_snapshot: _FieldSnapshot,
    value: object,
) -> _ObservedValue | None:
    if _is_null(value):
        return None

    ogr_type = field_snapshot.ogr_type
    if ogr_type == "OFTInteger" and field_snapshot.ogr_subtype == "OFSTBoolean":
        value_type = "boolean"
        display = "true" if bool(value) else "false"
        payload = display.encode("ascii")
    elif ogr_type in {"OFTInteger", "OFTInteger64"}:
        value_type = "integer"
        display = str(int(cast(SupportsInt, value)))
        payload = display.encode("ascii")
    elif ogr_type == "OFTReal":
        value_type = "real"
        real_value = float(cast(SupportsFloat, value))
        if not isfinite(real_value):
            display = "Infinity" if real_value > 0 else "-Infinity"
        else:
            display = repr(0.0 if real_value == 0.0 else real_value)
        payload = display.encode("ascii")
    elif ogr_type in {"OFTString", "OFTWideString"}:
        if not isinstance(value, str):
            raise TechnicalFailure(
                "delivery_package_unreadable",
                "Delivery Package field value has an invalid source representation.",
            )
        value_type = "string"
        display = value
        payload = value.encode("utf-8")
    elif ogr_type == "OFTDate":
        value_type = "date"
        display = str(value)
        payload = display.encode("ascii")
    elif ogr_type == "OFTTime":
        value_type = "time"
        display = value.isoformat() if hasattr(value, "isoformat") else str(value)
        payload = display.encode("ascii")
    elif ogr_type == "OFTDateTime":
        value_type = "datetime"
        display = str(value)
        payload = display.encode("ascii")
    elif ogr_type == "OFTBinary":
        if not isinstance(value, bytes | bytearray | memoryview):
            raise TechnicalFailure(
                "delivery_package_unreadable",
                "Delivery Package field value has an invalid source representation.",
            )
        value_type = "binary"
        payload = bytes(value)
        display = payload.hex()
    else:
        raise TechnicalFailure(
            "delivery_package_unreadable",
            f"Field type '{ogr_type}' cannot be evaluated for exact unique values.",
        )

    canonical_bytes = value_type.encode("ascii") + b":" + payload
    return _observed_value(value_type, display, canonical_bytes)


def _is_null(value: object) -> bool:
    import numpy as np

    if value is None:
        return True
    if isinstance(value, np.datetime64):
        return bool(np.isnat(value))
    if isinstance(value, np.floating):
        return bool(np.isnan(value))
    return False


def _observed_null() -> _ObservedValue:
    canonical_bytes = b"null"
    return _observed_value("null", "null", canonical_bytes)


def _observed_value(
    value_type: str,
    display: str,
    canonical_bytes: bytes,
) -> _ObservedValue:
    display_bytes = display.encode("utf-8")
    bounded_display_bytes = display_bytes[:_OBSERVED_VALUE_DISPLAY_BYTES]
    bounded_display = bounded_display_bytes.decode("utf-8", errors="ignore")
    return _ObservedValue(
        canonical_bytes=canonical_bytes,
        value_type=value_type,
        display=bounded_display,
        truncated=len(display_bytes) > len(bounded_display.encode("utf-8")),
    )


def _safe_representative_point(
    layer_snapshot: _LayerSnapshot,
    feature_index: int,
    *,
    transformer: Transformer | None,
) -> tuple[float, float] | None:
    from pyproj.exceptions import ProjError
    from shapely import from_wkb
    from shapely.errors import ShapelyError
    from shapely.geometry.base import BaseGeometry

    geometry_column = layer_snapshot.geometry
    if geometry_column is None or transformer is None:
        return None
    state = geometry_column.states[feature_index]
    if state.is_null or state.is_empty is not False or state.is_valid is not True:
        return None

    try:
        geometry = cast(BaseGeometry, from_wkb(geometry_column.values[feature_index]))
        representative_point = geometry.representative_point()
        x, y = transformer.transform(representative_point.x, representative_point.y)
    except ProjError, ShapelyError, TypeError, ValueError:
        return None
    if not isfinite(x) or not isfinite(y):
        return None
    return (x, y)


def _diagnostic_transformer(
    layer_snapshot: _LayerSnapshot,
    expected_crs: str,
) -> Transformer | None:
    from pyproj import CRS, Transformer
    from pyproj.exceptions import CRSError, ProjError

    geometry_column = layer_snapshot.geometry
    if geometry_column is None or geometry_column.crs is None:
        return None
    try:
        return Transformer.from_crs(
            CRS.from_user_input(geometry_column.crs),
            CRS.from_user_input(expected_crs),
            always_xy=True,
        )
    except CRSError, ProjError:
        return None


RULE_TYPE = _RuleType(
    name="unique_values",
    configuration=_UniqueValuesConfiguration,
    unknown_field=_Rejection("unknown_field", "unique_values config contains an unknown field."),
    facts=_facts,
    evaluate=_evaluate,
    repeated_selector=_repeated_selector,
)
