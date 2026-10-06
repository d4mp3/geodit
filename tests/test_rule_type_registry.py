from __future__ import annotations

import subprocess
import sys
from collections.abc import Mapping
from dataclasses import dataclass, fields
from typing import Annotated, Any, get_type_hints

import pytest

from geolint_core._facts import _Fact, _FactKind
from geolint_core._rule_types import REGISTRY
from geolint_core._rule_types._rule_type import _FactKinds, _RuleType
from geolint_core._validation_contract._specification import (
    _FieldRole,
    _LayerRole,
    _Name,
    _NameList,
    _NameRole,
    _Rejection,
)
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


def _fact(kind: str, *selectors: str) -> _Fact:
    return _Fact(_FactKind(kind), selectors)


@dataclass(frozen=True)
class _Derivation:
    configuration: dict[str, Any]
    roles: Mapping[str, _NameRole | None]
    repeated_selector: tuple[str, ...] | None
    requires: tuple[_Fact, ...]
    layers: tuple[str, ...]
    optional_requires: tuple[_Fact, ...] = ()
    produces: tuple[_Fact, ...] = ()


_LINES_LAYER = {"layer": _LayerRole(target=True)}
_SPATIAL_LINES = (
    _fact("layer_present", "lines"),
    _fact("crs_matches", "lines"),
    _fact("geometry_usable", "lines"),
    _fact("geometry_valid", "lines"),
)
_DERIVATIONS = {
    "required_layers": _Derivation(
        configuration={"layers": ("lines", "points")},
        roles={"layers": _LayerRole(target=False)},
        repeated_selector=None,
        requires=(),
        produces=(_fact("layer_present", "lines"), _fact("layer_present", "points")),
        layers=("lines", "points"),
    ),
    "required_columns": _Derivation(
        configuration={"layer": "lines", "columns": ("line_id", "name")},
        roles={
            "layer": _LayerRole(target=False),
            "columns": _FieldRole(layer="layer", target=False),
        },
        repeated_selector=None,
        requires=(_fact("layer_present", "lines"),),
        produces=(
            _fact("field_present", "lines", "line_id"),
            _fact("field_present", "lines", "name"),
        ),
        layers=("lines",),
    ),
    "field_types": _Derivation(
        configuration={"layer": "lines", "field": "line_id", "expected_type": "integer"},
        roles={
            **_LINES_LAYER,
            "field": _FieldRole(layer="layer", target=True),
            "expected_type": None,
        },
        repeated_selector=("lines", "line_id"),
        requires=(_fact("layer_present", "lines"), _fact("field_present", "lines", "line_id")),
        layers=("lines",),
    ),
    "unique_values": _Derivation(
        configuration={"layer": "lines", "field": "line_id", "null_policy": "reject"},
        roles={
            **_LINES_LAYER,
            "field": _FieldRole(layer="layer", target=True),
            "null_policy": None,
        },
        repeated_selector=("lines", "line_id"),
        requires=(_fact("layer_present", "lines"), _fact("field_present", "lines", "line_id")),
        layers=("lines",),
    ),
    "crs_present": _Derivation(
        configuration={"layer": "lines"},
        roles=_LINES_LAYER,
        repeated_selector=("lines",),
        requires=(_fact("layer_present", "lines"),),
        produces=(_fact("crs_present", "lines"),),
        layers=("lines",),
    ),
    "crs_matches": _Derivation(
        configuration={"layer": "lines"},
        roles=_LINES_LAYER,
        repeated_selector=("lines",),
        requires=(_fact("layer_present", "lines"), _fact("crs_present", "lines")),
        produces=(_fact("crs_matches", "lines"),),
        layers=("lines",),
    ),
    "geometry_not_empty": _Derivation(
        configuration={"layer": "lines"},
        roles=_LINES_LAYER,
        repeated_selector=("lines",),
        requires=(_fact("layer_present", "lines"),),
        produces=(_fact("geometry_usable", "lines"),),
        layers=("lines",),
    ),
    "geometry_valid": _Derivation(
        configuration={"layer": "lines"},
        roles=_LINES_LAYER,
        repeated_selector=("lines",),
        requires=(_fact("layer_present", "lines"), _fact("geometry_usable", "lines")),
        produces=(_fact("geometry_valid", "lines"),),
        layers=("lines",),
    ),
    "coordinate_range": _Derivation(
        configuration={"layer": "lines"},
        roles=_LINES_LAYER,
        repeated_selector=("lines",),
        requires=_SPATIAL_LINES,
        produces=(_fact("coordinate_in_range", "lines"),),
        layers=("lines",),
    ),
    "within_boundary": _Derivation(
        configuration={"layer": "lines"},
        roles=_LINES_LAYER,
        repeated_selector=("lines",),
        requires=_SPATIAL_LINES,
        optional_requires=(_fact("coordinate_in_range", "lines"),),
        layers=("lines",),
    ),
    "endpoint_near_feature": _Derivation(
        configuration={"line_layer": "lines", "target_layer": "points", "max_distance_m": 5.0},
        roles={
            "line_layer": _LayerRole(target=True),
            "target_layer": _LayerRole(target=True),
            "max_distance_m": None,
        },
        repeated_selector=("lines", "points"),
        # Each Layer's requirements stay together, which keeps the order of missing
        # prerequisite diagnostics.
        requires=(
            *_SPATIAL_LINES,
            _fact("layer_present", "points"),
            _fact("crs_matches", "points"),
            _fact("geometry_usable", "points"),
            _fact("geometry_valid", "points"),
        ),
        optional_requires=(
            _fact("coordinate_in_range", "lines"),
            _fact("coordinate_in_range", "points"),
        ),
        layers=("lines", "points"),
    ),
}


def test_every_rule_type_has_its_derivation_written_out() -> None:
    assert set(_DERIVATIONS) == set(REGISTRY)


@pytest.mark.parametrize("name", sorted(_DERIVATIONS))
def test_configuration_roles_derive_selector_facts_and_visible_layers(name: str) -> None:
    rule_type, expected = REGISTRY[name], _DERIVATIONS[name]
    configuration = rule_type.configuration(**expected.configuration)

    facts = rule_type.facts(configuration)

    assert dict(rule_type.roles) == expected.roles
    assert rule_type.repeated_selector(configuration) == expected.repeated_selector
    assert facts.requires == expected.requires
    assert facts.optional_requires == expected.optional_requires
    assert facts.produces == expected.produces
    assert rule_type.layers(configuration) == expected.layers


_REJECTION = _Rejection("invalid_rule_config", "Rule config is invalid.")


@dataclass(frozen=True)
class _FieldWithoutLayerConfiguration:
    field: Annotated[
        str, _Name(_REJECTION, _REJECTION, role=_FieldRole(layer="layer", target=True))
    ]


@dataclass(frozen=True)
class _TargetListConfiguration:
    layers: Annotated[
        tuple[str, ...],
        _NameList(_REJECTION, _REJECTION, _REJECTION, _REJECTION, role=_LayerRole(target=True)),
    ]


@dataclass(frozen=True)
class _LayerConfiguration:
    layer: Annotated[str, _Name(_REJECTION, _REJECTION, role=_LayerRole(target=True))]


@pytest.mark.parametrize(
    ("configuration", "fact_kinds"),
    [
        pytest.param(_FieldWithoutLayerConfiguration, _FactKinds(), id="field-without-layer"),
        pytest.param(_TargetListConfiguration, _FactKinds(), id="target-name-list"),
        pytest.param(
            _LayerConfiguration,
            _FactKinds(requires=(_FactKind.LAYER_PRESENT,)),
            id="hand-written-presence",
        ),
    ],
)
def test_a_rule_type_whose_roles_cannot_derive_its_facts_is_rejected(
    configuration: type[Any], fact_kinds: _FactKinds
) -> None:
    with pytest.raises(ValueError):
        _RuleType(
            name="invalid",
            configuration=configuration,
            unknown_field=_REJECTION,
            evaluate=lambda run, configuration: None,
            fact_kinds=fact_kinds,
        )


def test_a_layer_referenced_twice_keeps_both_references_requirements() -> None:
    rule_type = REGISTRY["endpoint_near_feature"]
    configuration = rule_type.configuration(
        line_layer="lines", target_layer="lines", max_distance_m=5.0
    )

    facts = rule_type.facts(configuration)

    assert facts.requires == _SPATIAL_LINES + _SPATIAL_LINES
    assert rule_type.repeated_selector(configuration) == ("lines", "lines")
    assert rule_type.layers(configuration) == ("lines",)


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
def test_package_import_and_contract_loading_import_no_native_library(
    contract_bytes: bytes,
) -> None:
    probe = (
        "import sys\n"
        "libraries = ('numpy', 'pyogrio', 'pyproj', 'shapely')\n"
        "def native(): return [name for name in libraries if name in sys.modules]\n"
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
