from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import cast

import numpy as np
from pyproj import CRS
from shapely import STRtree, from_wkb, line_merge
from shapely.errors import ShapelyError
from shapely.geometry import LineString, MultiLineString, Point
from shapely.geometry.base import BaseGeometry

from geolint_core import ResourceBudget, RuleOutcomeStatus, TechnicalFailure
from geolint_core._contracts import (
    _EndpointNearFeatureRule,
    _ValidationContract,
)
from geolint_core._execution import _ExecutionGuard
from geolint_core._facts import _Fact, _FactKind
from geolint_core._findings import (
    _FeatureTarget,
    _FieldTarget,
    _FindingHandle,
    _FindingsCollector,
    _FindingTarget,
    _LayerTarget,
    _RuleFindings,
)
from geolint_core._ingestion import (
    _DeliverySnapshot,
    _LayerSnapshot,
)
from geolint_core._rule_plan import _PlannedRule, _RulePlan
from geolint_core._rule_types._rule_type import _DeclaredRule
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
    spatial_candidate_pairs: int = 0
    endpoint_cache: dict[tuple[str, int], tuple[tuple[float, float], ...] | None] = field(
        default_factory=dict
    )
    target_tree_cache: dict[tuple[str, tuple[int, ...]], STRtree] = field(default_factory=dict)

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
        if isinstance(declaration, _DeclaredRule):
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
        else:
            _evaluate_rule(
                context,
                collector.for_rule(planned_rule),
                planned_rule,
                contract,
                available_layers,
                resource_budget=resource_budget,
            )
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


def _evaluate_rule(
    context: _ExecutionContext,
    rule_findings: _RuleFindings,
    planned_rule: _PlannedRule,
    contract: _ValidationContract,
    available_layers: Mapping[str, _LayerSnapshot],
    *,
    resource_budget: ResourceBudget,
) -> None:
    rule = planned_rule.declaration
    if isinstance(rule, _EndpointNearFeatureRule):
        _evaluate_endpoint_near_feature(
            context,
            rule_findings,
            planned_rule,
            rule,
            available_layers[rule.line_layer],
            available_layers[rule.target_layer],
            expected_crs=contract.expected_crs,
            resource_budget=resource_budget,
        )
    else:
        raise TechnicalFailure(
            "validation_engine_unimplemented",
            f"Rule type '{_rule_type(planned_rule)}' is not implemented yet.",
        )


def _outer_line_endpoints(geometry: BaseGeometry) -> tuple[tuple[float, float], ...] | None:
    if isinstance(geometry, MultiLineString):
        chains = line_merge(geometry)
        lines = (chains,) if isinstance(chains, LineString) else tuple(chains.geoms)
    elif isinstance(geometry, LineString):
        lines = (geometry,)
    else:
        return None
    counts: dict[tuple[float, float], int] = {}
    for line in lines:
        if line.is_empty or line.coords[0][:2] == line.coords[-1][:2]:
            continue
        for coordinate in (line.coords[0], line.coords[-1]):
            xy = (float(coordinate[0]), float(coordinate[1]))
            counts[xy] = counts.get(xy, 0) + 1
    return tuple(sorted(xy for xy, count in counts.items() if count == 1))


def _evaluate_endpoint_near_feature(
    context: _ExecutionContext,
    findings: _RuleFindings,
    planned_rule: _PlannedRule,
    rule: _EndpointNearFeatureRule,
    line_layer: _LayerSnapshot,
    target_layer: _LayerSnapshot,
    *,
    expected_crs: str,
    resource_budget: ResourceBudget,
) -> None:
    line_column = line_layer.geometry
    target_column = target_layer.geometry
    if line_column is None or target_column is None:
        raise AssertionError("endpoint_near_feature requires usable geometry")
    metres_per_unit = CRS.from_user_input(expected_crs).axis_info[0].unit_conversion_factor
    target_indexes = context.eligible_feature_indexes(
        planned_rule.requires + planned_rule.optional_requires,
        layer=rule.target_layer,
        feature_count=target_layer.feature_count,
    )
    tree: STRtree | None = None
    if target_indexes:
        tree_key = (rule.target_layer, target_indexes)
        tree = context.target_tree_cache.get(tree_key)
        if tree is None:
            try:
                target_geometries = [
                    cast(BaseGeometry, from_wkb(target_column.values[index]))
                    for index in target_indexes
                ]
                tree = STRtree(target_geometries)
            except ShapelyError as error:
                raise TechnicalFailure(
                    "validation_engine_failed",
                    "The validation engine could not index eligible target geometries.",
                ) from error
            context.target_tree_cache[tree_key] = tree
    rule_candidate_pairs = 0
    batch: list[tuple[int, int, tuple[float, float]]] = []
    # Each endpoint may tie with every target, so bound one native query's worst-case output.
    pair_window = min(
        100_000,
        resource_budget.max_spatial_candidate_pairs_per_rule,
        resource_budget.max_total_spatial_candidate_pairs - context.spatial_candidate_pairs,
    )
    batch_size = min(64, max(1, pair_window // len(target_indexes))) if tree is not None else 64

    for feature_index in context.eligible_feature_indexes(
        planned_rule.requires + planned_rule.optional_requires,
        layer=rule.line_layer,
        feature_count=line_layer.feature_count,
    ):
        if context.guard is not None:
            context.guard.check()
        endpoint_key = (rule.line_layer, feature_index)
        if endpoint_key not in context.endpoint_cache:
            try:
                geometry = cast(BaseGeometry, from_wkb(line_column.values[feature_index]))
                context.endpoint_cache[endpoint_key] = _outer_line_endpoints(geometry)
            except ShapelyError as error:
                raise TechnicalFailure(
                    "validation_engine_failed",
                    "The validation engine could not derive line endpoints.",
                ) from error
        endpoints = context.endpoint_cache[endpoint_key]
        if endpoints is None or not endpoints:
            reason = "nonlinear_geometry" if endpoints is None else "closed_line"
            findings.emit(
                _FeatureTarget(rule.line_layer, feature_index),
                (
                    f"Feature {feature_index} in layer '{rule.line_layer}' "
                    "has no outer line endpoints."
                ),
                {
                    "reason": reason,
                    "nearest_target_feature_ref": None,
                    "distance_m": None,
                    "max_distance_m": rule.max_distance_m,
                },
            )
            continue
        for endpoint_index, endpoint in enumerate(endpoints):
            batch.append((feature_index, endpoint_index, endpoint))
            if len(batch) == batch_size:
                rule_candidate_pairs += _evaluate_endpoint_batch(
                    context,
                    findings,
                    rule,
                    tree,
                    target_indexes,
                    batch,
                    metres_per_unit=metres_per_unit,
                    rule_candidate_pairs=rule_candidate_pairs,
                    resource_budget=resource_budget,
                )
                batch.clear()
    if batch:
        _evaluate_endpoint_batch(
            context,
            findings,
            rule,
            tree,
            target_indexes,
            batch,
            metres_per_unit=metres_per_unit,
            rule_candidate_pairs=rule_candidate_pairs,
            resource_budget=resource_budget,
        )


def _evaluate_endpoint_batch(
    context: _ExecutionContext,
    findings: _RuleFindings,
    rule: _EndpointNearFeatureRule,
    tree: STRtree | None,
    target_indexes: tuple[int, ...],
    batch: list[tuple[int, int, tuple[float, float]]],
    *,
    metres_per_unit: float,
    rule_candidate_pairs: int,
    resource_budget: ResourceBudget,
) -> int:
    nearest_by_endpoint: dict[int, tuple[float, int]] = {}
    pair_count = 0
    if tree is not None:
        try:
            matches, distances = tree.query_nearest(
                np.asarray([Point(endpoint) for _, _, endpoint in batch], dtype=object),
                all_matches=True,
                return_distance=True,
            )
        except ShapelyError as error:
            raise TechnicalFailure(
                "validation_engine_failed",
                "The validation engine could not evaluate endpoint proximity.",
            ) from error
        if context.guard is not None:
            context.guard.check()
        pair_count = len(distances)
        context.spatial_candidate_pairs += pair_count
        if (
            rule_candidate_pairs + pair_count > resource_budget.max_spatial_candidate_pairs_per_rule
            or context.spatial_candidate_pairs > resource_budget.max_total_spatial_candidate_pairs
        ):
            raise TechnicalFailure(
                "validation_work_limit_exceeded",
                "Validation exceeds the configured spatial candidate-pair limit.",
            )
        for position in range(pair_count):
            if context.guard is not None and position % 1024 == 0:
                context.guard.check()
            batch_index = int(matches[0, position])
            target_index = target_indexes[int(matches[1, position])]
            candidate = (float(distances[position]), target_index)
            current = nearest_by_endpoint.get(batch_index)
            if current is None or candidate < current:
                nearest_by_endpoint[batch_index] = candidate
    for batch_index, (feature_index, endpoint_index, endpoint) in enumerate(batch):
        if context.guard is not None:
            context.guard.check()
        nearest = nearest_by_endpoint.get(batch_index)
        distance_m = nearest[0] * metres_per_unit if nearest is not None else None
        if distance_m is not None and distance_m <= rule.max_distance_m:
            continue
        nearest_index = nearest[1] if nearest is not None else None
        findings.emit(
            _FeatureTarget(rule.line_layer, feature_index, part=endpoint_index),
            (
                f"Endpoint {endpoint_index} of feature {feature_index} in layer "
                f"'{rule.line_layer}' is not within {rule.max_distance_m} metres "
                f"of an eligible feature in layer '{rule.target_layer}'."
            ),
            {
                "endpoint": endpoint,
                "nearest_target_feature_ref": (
                    {"index": nearest_index} if nearest_index is not None else None
                ),
                "distance_m": distance_m,
                "max_distance_m": rule.max_distance_m,
            },
            endpoint,
        )
    return pair_count


def _rule_type(rule: _PlannedRule) -> str:
    declaration = rule.declaration
    if isinstance(declaration, _DeclaredRule):
        return declaration.rule_type.name
    if isinstance(declaration, _EndpointNearFeatureRule):
        return "endpoint_near_feature"
    raise AssertionError("sealed Rule declaration type is unknown")
