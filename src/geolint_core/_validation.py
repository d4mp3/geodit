from __future__ import annotations

from dataclasses import dataclass, field

from geolint_core import ResourceBudget, RuleOutcomeStatus
from geolint_core._contracts import _ValidationContract
from geolint_core._execution import _ExecutionGuard
from geolint_core._facts import _Fact, _FactKind
from geolint_core._findings import (
    _FeatureTarget,
    _FieldTarget,
    _FindingHandle,
    _FindingsCollector,
    _FindingTarget,
    _LayerTarget,
)
from geolint_core._ingestion import _DeliverySnapshot
from geolint_core._rule_plan import _RulePlan
from geolint_core._rule_types._run import _RuleRun, _RunState
from geolint_core._validation_result import _OutcomeDraft, _RulePlanEvaluation


@dataclass(frozen=True)
class _FactAvailability:
    root_references: tuple[_FindingHandle, ...] = ()
    excluded_feature_indexes: tuple[int, ...] = ()


@dataclass
class _ExecutionContext:
    guard: _ExecutionGuard | None = None
    facts: dict[_Fact, _FactAvailability] = field(default_factory=dict)

    def record(self, fact: _Fact, availability: _FactAvailability) -> None:
        self.facts[fact] = availability

    def root_references_for(self, facts: tuple[_Fact, ...]) -> tuple[_FindingHandle, ...]:
        return tuple(
            dict.fromkeys(
                root for required in facts for root in self.facts[required].root_references
            )
        )

    def eligible_feature_indexes(
        self,
        facts: tuple[_Fact, ...],
        *,
        layer: str,
        feature_count: int,
    ) -> tuple[int, ...]:
        excluded = {
            feature_index
            for required in facts
            if required.selectors and required.selectors[0] == layer
            for feature_index in self.facts[required].excluded_feature_indexes
        }
        return tuple(index for index in range(feature_count) if index not in excluded)


def evaluate_rule_plan(
    plan: _RulePlan,
    contract: _ValidationContract,
    package_snapshot: _DeliverySnapshot,
    *,
    resource_budget: ResourceBudget,
    guard: _ExecutionGuard | None = None,
) -> _RulePlanEvaluation:
    available_layers = {layer.name: layer for layer in package_snapshot.layers}
    context = _ExecutionContext(guard=guard)
    run_state = _RunState()
    collector = _FindingsCollector(max_findings=resource_budget.max_findings)
    outcome_drafts: dict[int, _OutcomeDraft] = {}

    for planned_rule in plan.execution_order:
        if guard is not None:
            guard.check()
        # Feature exclusions are deliberately absent here: only whole-target roots can
        # prevent a Rule from completing on its remaining eligible features.
        roots = context.root_references_for(planned_rule.requires + planned_rule.optional_requires)
        if roots:
            outcome_drafts[planned_rule.declaration_index] = _OutcomeDraft(
                RuleOutcomeStatus.NOT_EVALUATED,
                roots,
            )
            for produced in planned_rule.produces:
                context.record(produced, _FactAvailability(root_references=roots))
            continue

        declaration = planned_rule.declaration
        run = _RuleRun(
            rule_type=declaration.rule_type,
            findings=collector.for_rule(planned_rule),
            prerequisites=planned_rule.requires + planned_rule.optional_requires,
            context=context,
            state=run_state,
            layers=available_layers,
            expected_crs=contract.expected_crs,
            boundary=contract.boundary,
            resource_budget=resource_budget,
        )
        declaration.rule_type.evaluate(run, declaration.configuration)
        for produced in planned_rule.produces:
            context.record(produced, _settled_availability(produced, run.emitted))
        outcome_drafts[planned_rule.declaration_index] = _OutcomeDraft(RuleOutcomeStatus.COMPLETED)

    return _RulePlanEvaluation(outcomes=outcome_drafts, collected_findings=collector.collect())


def _settled_availability(
    fact: _Fact,
    emitted: tuple[tuple[_FindingTarget, _FindingHandle], ...],
) -> _FactAvailability:
    layer = fact.selectors[0]
    fact_target: _FindingTarget = (
        _FieldTarget(layer, fact.selectors[1])
        if fact.kind is _FactKind.FIELD_PRESENT
        else _LayerTarget(layer)
    )
    return _FactAvailability(
        root_references=tuple(handle for target, handle in emitted if target == fact_target),
        excluded_feature_indexes=tuple(
            dict.fromkeys(
                target.index
                for target, _ in emitted
                if isinstance(target, _FeatureTarget) and target.layer == layer
            )
        ),
    )
