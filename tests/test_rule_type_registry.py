from __future__ import annotations

import subprocess
import sys
from dataclasses import fields
from typing import get_type_hints

import pytest

from geolint_core._rule_types import REGISTRY

_HISTORICAL_RULE_TYPES = {
    "required_layers",
    "required_columns",
    "field_types",
    "unique_values",
    "crs_present",
    "crs_matches",
    "geometry_not_empty",
    "geometry_valid",
    "coordinate_range",
    "within_boundary",
    "endpoint_near_feature",
}


def test_every_configuration_specification_matches_its_field_type() -> None:
    for name, rule_type in REGISTRY.items():
        assert rule_type.name == name
        field_types = get_type_hints(rule_type.configuration)
        specifications = dict(rule_type.specifications)
        assert set(specifications) == {field.name for field in fields(rule_type.configuration)}
        for field_name, specification in specifications.items():
            assert field_types[field_name] == specification.value_type, (name, field_name)


def test_the_registry_holds_exactly_the_historical_sealed_set() -> None:
    assert set(REGISTRY) == _HISTORICAL_RULE_TYPES


_CONTRACT_HEADER = (
    b"schema_version: 1\n"
    b"contract_id: phase01-reference\n"
    b"contract_version: 1.0.0\n"
    b"expected_crs: EPSG:2180\n"
)


@pytest.mark.parametrize(
    "contract",
    [
        pytest.param(
            _CONTRACT_HEADER + b"rules:\n"
            b"  - {rule_id: lines_required, type: required_layers, severity: error,\n"
            b"     suggested_action: Add lines., config: {layers: [lines]}}\n",
            id="layer-rule",
        ),
        pytest.param(
            _CONTRACT_HEADER + b"boundary: {bbox: [100000, 100000, 900000, 900000]}\n"
            b"rules:\n"
            + b"".join(
                b"  - {rule_id: lines_%s, type: %s, severity: error,\n"
                b"     suggested_action: Fix lines., config: {%s}}\n" % (name, name, config)
                for name, config in (
                    (b"required_layers", b"layers: [lines]"),
                    (b"crs_present", b"layer: lines"),
                    (b"crs_matches", b"layer: lines"),
                    (b"geometry_not_empty", b"layer: lines"),
                    (b"geometry_valid", b"layer: lines"),
                    (b"coordinate_range", b"layer: lines"),
                    (b"within_boundary", b"layer: lines"),
                )
            ),
            id="bbox-boundary",
        ),
    ],
)
def test_package_import_and_contract_loading_import_no_native_geometry_or_projection_library(
    contract: bytes,
) -> None:
    probe = (
        "import sys\n"
        "def native(): return sorted(n for n in ('shapely', 'pyproj') if n in sys.modules)\n"
        "import geolint_core\n"
        "print('package', native())\n"
        f"geolint_core.load_validation_contract({contract!r})\n"
        "print('contract', native())\n"
    )

    completed = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, check=True
    )

    assert completed.stdout == "package []\ncontract []\n"


def test_unique_values_is_defined_by_the_rule_type_registry() -> None:
    rule_type = REGISTRY["unique_values"]

    assert dict(rule_type.specifications).keys() == {"layer", "field", "null_policy"}


def test_endpoint_near_feature_is_defined_by_the_rule_type_registry() -> None:
    rule_type = REGISTRY["endpoint_near_feature"]

    assert dict(rule_type.specifications).keys() == {
        "line_layer",
        "target_layer",
        "max_distance_m",
    }
