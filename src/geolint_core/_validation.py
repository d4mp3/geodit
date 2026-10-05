from __future__ import annotations

from geolint_core._dataset import _Dataset
from geolint_core._execution import _ExecutionGuard
from geolint_core._execution_profile import ResourceBudget
from geolint_core._facts import _FactSettlement
from geolint_core._findings import _FindingsCollector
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
        provenance = build_result_provenance(validation_contract, dataset)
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
    settlement = _FactSettlement()
    run_state = _RunState()
    collector = _FindingsCollector(max_findings=resource_budget.max_findings)
    outcome_drafts: dict[int, _OutcomeDraft] = {}

    for planned_rule in plan.execution_order:
        guard.check()
        # Feature exclusions are deliberately absent here: only whole-target roots can
        # prevent a Rule from completing on its remaining eligible features.
        prerequisites = planned_rule.prerequisites
        roots = settlement.roots(prerequisites)
        if roots:
            outcome_drafts[planned_rule.declaration_index] = _OutcomeDraft(
                RuleOutcomeStatus.NOT_EVALUATED,
                roots,
            )
            settlement.withhold(planned_rule.produces, roots)
            continue

        declaration = planned_rule.declaration
        run = _RuleRun(
            rule_type=declaration.rule_type,
            findings=collector.for_rule(planned_rule),
            prerequisites=prerequisites,
            excluded_features=settlement.excluded_features(prerequisites),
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
        settlement.settle(planned_rule.produces, run.emitted)
        outcome_drafts[planned_rule.declaration_index] = _OutcomeDraft(RuleOutcomeStatus.COMPLETED)

    return _RulePlanEvaluation(outcomes=outcome_drafts, collected_findings=collector.collect())
