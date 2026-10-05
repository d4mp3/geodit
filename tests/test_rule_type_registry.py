from __future__ import annotations

import subprocess
import sys
from dataclasses import fields
from typing import get_type_hints

import pytest

from geolint_core._rule_types import REGISTRY
from support.contracts import contract, rule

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


@pytest.mark.parametrize(
    "contract_bytes",
    [
        pytest.param(
            contract(
                rule(
                    "lines_required",
                    "required_layers",
                    "{layers: [lines]}",
                    suggested_action="Add lines.",
                )
            ),
            id="layer-rule",
        ),
        pytest.param(
            contract(
                *(
                    rule(f"lines_{name}", name, config, suggested_action="Fix lines.")
                    for name, config in (
                        ("required_layers", "{layers: [lines]}"),
                        ("crs_present", "{layer: lines}"),
                        ("crs_matches", "{layer: lines}"),
                        ("geometry_not_empty", "{layer: lines}"),
                        ("geometry_valid", "{layer: lines}"),
                        ("coordinate_range", "{layer: lines}"),
                        ("within_boundary", "{layer: lines}"),
                    )
                ),
                boundary="{bbox: [100000, 100000, 900000, 900000]}",
            ),
            id="bbox-boundary",
        ),
    ],
)
def test_package_import_and_contract_loading_import_no_native_geometry_or_projection_library(
    contract_bytes: bytes,
) -> None:
    probe = (
        "import sys\n"
        "def native(): return sorted(n for n in ('shapely', 'pyproj') if n in sys.modules)\n"
        "import geolint_core\n"
        "print('package', native())\n"
        f"geolint_core.load_validation_contract({contract_bytes!r})\n"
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
