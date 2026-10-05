from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from typing import Any, Final

from geolint_core._diagnostics import _Diagnostic, _raise_contract_error
from geolint_core._facts import _Fact, _FactKind, _FactProviders
from geolint_core._rule_types._rule_type import _DeclaredRule
from geolint_core._validation_contract._schema import _ValidationContract


@dataclass(frozen=True)
class _PrerequisiteMessages:
    duplicate_provider: str
    missing_provider: str
    non_blocking_provider: str


# Fact kinds are engine vocabulary, so these texts are fixed for every contract and no
# message repeats a Layer or field name from it.
_PREREQUISITE_MESSAGES: Final = {
    kind: _PrerequisiteMessages(
        f"More than one Rule provides the {kind} prerequisite.",
        f"No Rule provides the {kind} prerequisite.",
        f"The Rule providing the {kind} prerequisite must be blocking.",
    )
    for kind in _FactKind
}


@dataclass(frozen=True)
class _PlannedRule:
    declaration_index: int
    declaration: _DeclaredRule[Any]
    requires: tuple[_Fact, ...]
    optional_requires: tuple[_Fact, ...]
    produces: tuple[_Fact, ...]

    @property
    def is_blocking(self) -> bool:
        return self.declaration.header.severity.is_blocking

    @property
    def prerequisites(self) -> tuple[_Fact, ...]:
        return self.requires + self.optional_requires

    @property
    def layers(self) -> tuple[str, ...]:
        """The Layers this Rule's facts name, which are the only Layers it may read."""
        return tuple(dict.fromkeys(fact.layer for fact in self.prerequisites + self.produces))


@dataclass(frozen=True)
class _RulePlan:
    declaration_order: tuple[_PlannedRule, ...]
    execution_order: tuple[_PlannedRule, ...]


def compile_rule_plan(contract: _ValidationContract) -> _RulePlan:
    declaration_order = tuple(
        _plan_rule(index, declaration) for index, declaration in enumerate(contract.rules)
    )
    providers = _FactProviders(declaration_order)
    declaration_order = tuple(
        replace(rule, optional_requires=providers.bound_optional(rule.optional_requires))
        for rule in declaration_order
    )
    diagnostics = _validate_plan(declaration_order, providers)
    if diagnostics:
        _raise_contract_error(diagnostics)

    dependencies = {
        rule.declaration_index: {
            providers.of(fact)[0].declaration_index for fact in rule.prerequisites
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
    providers: _FactProviders[_PlannedRule],
) -> list[_Diagnostic]:
    diagnostics: list[_Diagnostic] = []
    for fact, fact_providers in providers.by_fact():
        if len(fact_providers) > 1:
            for provider in fact_providers:
                diagnostics.append(
                    _Diagnostic(
                        "duplicate_prerequisite_provider",
                        f"$.rules[{provider.declaration_index}]",
                        _PREREQUISITE_MESSAGES[fact.kind].duplicate_provider,
                    )
                )

    for rule in declaration_order:
        for fact in rule.prerequisites:
            fact_providers = providers.of(fact)
            if not fact_providers:
                diagnostics.append(
                    _Diagnostic(
                        "missing_prerequisite_provider",
                        f"$.rules[{rule.declaration_index}]",
                        _PREREQUISITE_MESSAGES[fact.kind].missing_provider,
                    )
                )
            elif len(fact_providers) == 1 and not fact_providers[0].is_blocking:
                diagnostics.append(
                    _Diagnostic(
                        "non_blocking_prerequisite_provider",
                        f"$.rules[{fact_providers[0].declaration_index}].severity",
                        _PREREQUISITE_MESSAGES[fact.kind].non_blocking_provider,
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


def _semantic_selector(declaration: _DeclaredRule[Any]) -> tuple[str, ...] | None:
    rule_type = declaration.rule_type
    if rule_type.repeated_selector is None:
        return None
    return (rule_type.name, *rule_type.repeated_selector(declaration.configuration))


def _plan_rule(index: int, declaration: _DeclaredRule[Any]) -> _PlannedRule:
    facts = declaration.rule_type.facts(declaration.configuration)
    return _PlannedRule(index, declaration, facts.requires, facts.optional_requires, facts.produces)
