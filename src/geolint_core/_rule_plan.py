from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from geolint_core._contracts import (
    _EndpointNearFeatureRule,
    _LayerRule,
    _RuleDeclaration,
    _UniqueValuesRule,
    _ValidationContract,
)
from geolint_core._diagnostics import _Diagnostic, _raise_contract_error
from geolint_core._facts import (
    _coordinate_range_fact,
    _Fact,
    _FactKind,
    _field_fact,
    _layer_fact,
    _spatial_requirements,
)
from geolint_core._rule_types._rule_type import _DeclaredRule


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
            elif len(fact_providers) == 1 and not (
                fact_providers[0].declaration.header.severity.is_blocking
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
    if isinstance(declaration, _DeclaredRule):
        rule_type = declaration.rule_type
        if rule_type.repeated_selector is None:
            return None
        return (rule_type.name, *rule_type.repeated_selector(declaration.configuration))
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
    if isinstance(declaration, _DeclaredRule):
        facts = declaration.rule_type.facts(declaration.configuration)
        return _PlannedRule(
            index, declaration, facts.requires, facts.optional_requires, facts.produces
        )
    optional_requires: tuple[_Fact, ...] = ()
    if isinstance(declaration, _UniqueValuesRule):
        requires: tuple[_Fact, ...] = (
            _layer_fact(declaration.layer),
            _field_fact(declaration.layer, declaration.field),
        )
        produces: tuple[_Fact, ...] = ()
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
            and providers[fact][0].declaration.header.severity.is_blocking
        ),
        produces=rule.produces,
    )
