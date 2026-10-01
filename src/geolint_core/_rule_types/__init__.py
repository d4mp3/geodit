"""The sealed registry of built-in Rule Types (ADR 0007)."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from geolint_core._rule_types import (
    coordinate_range,
    crs_matches,
    crs_present,
    endpoint_near_feature,
    field_types,
    geometry_not_empty,
    geometry_valid,
    required_columns,
    required_layers,
    unique_values,
    within_boundary,
)
from geolint_core._rule_types._rule_type import _RuleType

# Each Rule Type has its own configuration type, which a single Mapping cannot name.
REGISTRY: Mapping[str, _RuleType[Any]] = MappingProxyType(
    {
        rule_type.name: rule_type
        for rule_type in (
            required_layers.RULE_TYPE,
            required_columns.RULE_TYPE,
            field_types.RULE_TYPE,
            unique_values.RULE_TYPE,
            crs_present.RULE_TYPE,
            crs_matches.RULE_TYPE,
            geometry_not_empty.RULE_TYPE,
            geometry_valid.RULE_TYPE,
            coordinate_range.RULE_TYPE,
            within_boundary.RULE_TYPE,
            endpoint_near_feature.RULE_TYPE,
        )
    }
)
