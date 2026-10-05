from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from geolint_core._dataset import _Dataset
from geolint_core._execution import _ExecutionGuard
from geolint_core._execution_profile import ResourceBudget
from geolint_core._facts import _Fact, _FactKind
from geolint_core._findings import (
    _FeatureTarget,
    _FieldTarget,
    _FindingHandle,
    _FindingsCollector,
    _FindingTarget,
    _LayerTarget,
)
from geolint_core._provenance import build_result_provenance
from geolint_core._result_assembly import (
    _OutcomeDraft,
    _RulePlanEvaluation,
    assemble_validation_result,
)
from geolint_core._rule_outcome import RuleOutcomeStatus
from geolint_core._rule_types._run import _RuleRun, _RunState
from geolint_core._technical_failure import TechnicalFailure, unexpected_failure
from geolint_core._validation_contract import ValidationContract
from geolint_core._validation_contract._plan import _RulePlan
from geolint_core._validation_contract._schema import _ValidationContract
from geolint_core._validation_result import ValidationResult


@dataclass(frozen=True)
class _FactAvailability:
    root_references: tuple[_FindingHandle, ...] = ()
    excluded_feature_indexes: tuple[int, ...] = ()


@dataclass
class _FactTable:
    facts: dict[_Fact, _FactAvailability] = field(default_factory=dict)

    def record(self, fact: _Fact, availability: _FactAvailability) -> None:
        self.facts[fact] = availability

    def root_references_for(self, facts: tuple[_Fact, ...]) -> tuple[_FindingHandle, ...]:
        return tuple(
            dict.fromkeys(
                root for required in facts for root in self.facts[required].root_references
            )
        )

    def excluded_features_by_layer(self, facts: tuple[_Fact, ...]) -> dict[str, frozenset[int]]:
        excluded: defaultdict[str, set[int]] = defaultdict(set)
        for required in facts:
            excluded[required.layer].update(self.facts[required].excluded_feature_indexes)
        return {layer: frozenset(indexes) for layer, indexes in excluded.items()}


def evaluate_dataset(
    validation_contract: ValidationContract,
    dataset: _Dataset,
    *,
    resource_budget: ResourceBudget,
    guard: _ExecutionGuard,
) -> ValidationResult:
    """Evaluate a checked Validation Contract against a Dataset, however it was obtained.

    Public validation reaches Rule evaluation only through here, so evaluating an
    in-memory Dataset yields exactly the Validation Result validation would. The guard
    is the caller's, so one deadline spans the whole Validation Run.
    """

    try:
        contract, plan = validation_contract._contract, validation_contract._plan
        evaluation = _evaluate_rule_plan(
            plan, contract, dataset, resource_budget=resource_budget, guard=guard
        )
        provenance = build_result_provenance(
            contract,
            dataset,
            validation_contract_sha256=validation_contract._content_sha256,
        )
        result = assemble_validation_result(plan, evaluation, provenance)
        guard.check()
        return result
    except TechnicalFailure:
        raise
    except Exception as error:
        raise unexpected_failure(error) from error


def _evaluate_rule_plan(
    plan: _RulePlan,
    contract: _ValidationContract,
    dataset: _Dataset,
    *,
    resource_budget: ResourceBudget,
    guard: _ExecutionGuard,
) -> _RulePlanEvaluation:
    available_layers = {layer.name: layer for layer in dataset.layers}
    fact_table = _FactTable()
    run_state = _RunState()
    collector = _FindingsCollector(max_findings=resource_budget.max_findings)
    outcome_drafts: dict[int, _OutcomeDraft] = {}

    for planned_rule in plan.execution_order:
        guard.check()
        # Feature exclusions are deliberately absent here: only whole-target roots can
        # prevent a Rule from completing on its remaining eligible features.
        prerequisites = planned_rule.requires + planned_rule.optional_requires
        roots = fact_table.root_references_for(prerequisites)
        if roots:
            outcome_drafts[planned_rule.declaration_index] = _OutcomeDraft(
                RuleOutcomeStatus.NOT_EVALUATED,
                roots,
            )
            for produced in planned_rule.produces:
                fact_table.record(produced, _FactAvailability(root_references=roots))
            continue

        declaration = planned_rule.declaration
        run = _RuleRun(
            rule_type=declaration.rule_type,
            findings=collector.for_rule(planned_rule),
            excluded_features=fact_table.excluded_features_by_layer(prerequisites),
            guard=guard,
            state=run_state,
            layers={
                name: available_layers[name]
                for name in planned_rule.layers
                if name in available_layers
            },
            expected_crs=contract.expected_crs,
            boundary=contract.boundary,
            resource_budget=resource_budget,
        )
        declaration.rule_type.evaluate(run, declaration.configuration)
        for produced in planned_rule.produces:
            fact_table.record(produced, _settled_availability(produced, run.emitted))
        outcome_drafts[planned_rule.declaration_index] = _OutcomeDraft(RuleOutcomeStatus.COMPLETED)

    return _RulePlanEvaluation(outcomes=outcome_drafts, collected_findings=collector.collect())


def _settled_availability(
    fact: _Fact,
    emitted: tuple[tuple[_FindingTarget, _FindingHandle], ...],
) -> _FactAvailability:
    layer = fact.layer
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
