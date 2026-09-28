from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from enum import StrEnum

from geolint_core import Severity
from geolint_core._contracts import (
    _Diagnostic,
    _EndpointNearFeatureRule,
    _FieldTypesRule,
    _LayerRule,
    _raise_contract_error,
    _RequiredColumnsRule,
    _RequiredLayersRule,
    _RuleDeclaration,
    _UniqueValuesRule,
    _ValidationContract,
)

_BLOCKING_SEVERITIES = frozenset({Severity.ERROR, Severity.CRITICAL})


class _FactKind(StrEnum):
    LAYER_PRESENT = "layer_present"
    FIELD_PRESENT = "field_present"
    CRS_PRESENT = "crs_present"
    CRS_MATCHES = "crs_matches"
    GEOMETRY_USABLE = "geometry_usable"
    GEOMETRY_VALID = "geometry_valid"
    COORDINATE_IN_RANGE = "coordinate_in_range"


@dataclass(frozen=True, order=True)
class _Fact:
    kind: _FactKind
    selectors: tuple[str, ...]


@dataclass(frozen=True)
class _PlannedRule:
    declaration_index: int
    declaration: _RuleDeclaration
    requires: tuple[_Fact, ...]
    optional_requires: tuple[_Fact, ...]
    produces: tuple[_Fact, ...]


@dataclass(frozen=True)
class _RulePlan:
    declaration_order: tuple[_PlannedRule, ...]
    execution_order: tuple[_PlannedRule, ...]


def compile_rule_plan(contract: _ValidationContract) -> _RulePlan:
    declaration_order = tuple(
        _plan_rule(index, declaration) for index, declaration in enumerate(contract.rules)
    )
    providers: defaultdict[_Fact, list[_PlannedRule]] = defaultdict(list)
    for rule in declaration_order:
        for fact in rule.produces:
            providers[fact].append(rule)

    declaration_order = tuple(
        _resolve_optional_requirements(rule, providers) for rule in declaration_order
    )
    diagnostics = _validate_plan(declaration_order, providers)
    if diagnostics:
        _raise_contract_error(diagnostics)

    dependencies = {
        rule.declaration_index: {
            providers[fact][0].declaration_index for fact in rule.requires + rule.optional_requires
        }
        for rule in declaration_order
    }
    remaining = {rule.declaration_index: rule for rule in declaration_order}
    execution_order: list[_PlannedRule] = []
    while remaining:
        ready = sorted(
            (
                rule
                for index, rule in remaining.items()
                if dependencies[index].isdisjoint(remaining)
            ),
            key=lambda rule: rule.declaration_index,
        )
        if not ready:
            raise AssertionError("derived Rule dependencies must be acyclic")
        for rule in ready:
            execution_order.append(rule)
            del remaining[rule.declaration_index]
    return _RulePlan(declaration_order, tuple(execution_order))


def _validate_plan(
    declaration_order: tuple[_PlannedRule, ...],
    providers: dict[_Fact, list[_PlannedRule]],
) -> list[_Diagnostic]:
    diagnostics: list[_Diagnostic] = []
    for fact, fact_providers in sorted(providers.items()):
        if len(fact_providers) > 1:
            for provider in fact_providers:
                diagnostics.append(
                    _Diagnostic(
                        "duplicate_prerequisite_provider",
                        f"$.rules[{provider.declaration_index}]",
                        f"More than one Rule provides {_fact_description(fact)}.",
                    )
                )

    for rule in declaration_order:
        for fact in rule.requires + rule.optional_requires:
            fact_providers = providers.get(fact, [])
            if not fact_providers:
                diagnostics.append(
                    _Diagnostic(
                        "missing_prerequisite_provider",
                        f"$.rules[{rule.declaration_index}]",
                        f"No Rule provides {_fact_description(fact)}.",
                    )
                )
            elif len(fact_providers) == 1 and (
                fact_providers[0].declaration.severity not in _BLOCKING_SEVERITIES
            ):
                diagnostics.append(
                    _Diagnostic(
                        "non_blocking_prerequisite_provider",
                        f"$.rules[{fact_providers[0].declaration_index}].severity",
                        f"The Rule providing {_fact_description(fact)} must be blocking.",
                    )
                )

    selector_rules: defaultdict[tuple[str, ...], list[_PlannedRule]] = defaultdict(list)
    for rule in declaration_order:
        selector = _semantic_selector(rule.declaration)
        if selector is not None:
            selector_rules[selector].append(rule)
    for repeated_rules in selector_rules.values():
        if len(repeated_rules) > 1:
            for rule in repeated_rules:
                diagnostics.append(
                    _Diagnostic(
                        "repeated_rule_selector",
                        f"$.rules[{rule.declaration_index}]",
                        "Only one Rule of this type may use the same exact selector.",
                    )
                )
    return diagnostics


def _semantic_selector(declaration: _RuleDeclaration) -> tuple[str, ...] | None:
    if isinstance(declaration, _FieldTypesRule):
        return ("field_types", declaration.layer, declaration.field)
    if isinstance(declaration, _UniqueValuesRule):
        return ("unique_values", declaration.layer, declaration.field)
    if isinstance(declaration, _LayerRule):
        return (declaration.rule_type, declaration.layer)
    if isinstance(declaration, _EndpointNearFeatureRule):
        return (
            "endpoint_near_feature",
            declaration.line_layer,
            declaration.target_layer,
        )
    return None


def _fact_description(fact: _Fact) -> str:
    selectors = ", ".join(repr(selector) for selector in fact.selectors)
    return f"the {fact.kind} prerequisite for {selectors}"


def _plan_rule(index: int, declaration: _RuleDeclaration) -> _PlannedRule:
    optional_requires: tuple[_Fact, ...] = ()
    if isinstance(declaration, _RequiredLayersRule):
        requires: tuple[_Fact, ...] = ()
        produces = tuple(_layer_fact(layer) for layer in declaration.layers)
    elif isinstance(declaration, _RequiredColumnsRule):
        requires = (_layer_fact(declaration.layer),)
        produces = tuple(_field_fact(declaration.layer, column) for column in declaration.columns)
    elif isinstance(declaration, _FieldTypesRule | _UniqueValuesRule):
        requires = (
            _layer_fact(declaration.layer),
            _field_fact(declaration.layer, declaration.field),
        )
        produces = ()
    elif isinstance(declaration, _LayerRule):
        requires, optional_requires, produces = _plan_layer_rule(declaration)
    elif isinstance(declaration, _EndpointNearFeatureRule):
        requires = tuple(
            fact
            for layer in (declaration.line_layer, declaration.target_layer)
            for fact in _spatial_requirements(layer)
        )
        optional_requires = (
            _coordinate_range_fact(declaration.line_layer),
            _coordinate_range_fact(declaration.target_layer),
        )
        produces = ()
    else:
        raise AssertionError("sealed Rule declaration type is unknown")
    return _PlannedRule(index, declaration, requires, optional_requires, produces)


def _plan_layer_rule(
    declaration: _LayerRule,
) -> tuple[tuple[_Fact, ...], tuple[_Fact, ...], tuple[_Fact, ...]]:
    layer = declaration.layer
    if declaration.rule_type == "crs_present":
        return ((_layer_fact(layer),), (), (_Fact(_FactKind.CRS_PRESENT, (layer,)),))
    if declaration.rule_type == "crs_matches":
        return (
            (_layer_fact(layer), _Fact(_FactKind.CRS_PRESENT, (layer,))),
            (),
            (_Fact(_FactKind.CRS_MATCHES, (layer,)),),
        )
    if declaration.rule_type == "geometry_not_empty":
        return ((_layer_fact(layer),), (), (_Fact(_FactKind.GEOMETRY_USABLE, (layer,)),))
    if declaration.rule_type == "geometry_valid":
        return (
            (_layer_fact(layer), _Fact(_FactKind.GEOMETRY_USABLE, (layer,))),
            (),
            (_Fact(_FactKind.GEOMETRY_VALID, (layer,)),),
        )
    if declaration.rule_type == "coordinate_range":
        return (_spatial_requirements(layer), (), (_coordinate_range_fact(layer),))
    if declaration.rule_type == "within_boundary":
        return (
            _spatial_requirements(layer),
            (_coordinate_range_fact(layer),),
            (),
        )
    raise AssertionError("sealed layer Rule type is unknown")


def _resolve_optional_requirements(
    rule: _PlannedRule,
    providers: dict[_Fact, list[_PlannedRule]],
) -> _PlannedRule:
    return _PlannedRule(
        declaration_index=rule.declaration_index,
        declaration=rule.declaration,
        requires=rule.requires,
        optional_requires=tuple(
            fact
            for fact in rule.optional_requires
            if len(providers.get(fact, ())) == 1
            and providers[fact][0].declaration.severity in _BLOCKING_SEVERITIES
        ),
        produces=rule.produces,
    )


def _layer_fact(layer: str) -> _Fact:
    return _Fact(_FactKind.LAYER_PRESENT, (layer,))


def _field_fact(layer: str, field: str) -> _Fact:
    return _Fact(_FactKind.FIELD_PRESENT, (layer, field))


def _coordinate_range_fact(layer: str) -> _Fact:
    return _Fact(_FactKind.COORDINATE_IN_RANGE, (layer,))


def _spatial_requirements(layer: str) -> tuple[_Fact, ...]:
    return (
        _layer_fact(layer),
        _Fact(_FactKind.CRS_MATCHES, (layer,)),
        _Fact(_FactKind.GEOMETRY_USABLE, (layer,)),
        _Fact(_FactKind.GEOMETRY_VALID, (layer,)),
    )
