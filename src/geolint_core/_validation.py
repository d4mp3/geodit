from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from hashlib import sha256
from math import isfinite
from typing import SupportsFloat, SupportsInt, cast

import numpy as np
from pyproj import CRS, Transformer
from pyproj.exceptions import CRSError, ProjError
from shapely import STRtree, from_wkb, get_coordinates, line_merge
from shapely.errors import ShapelyError
from shapely.geometry import LineString, MultiLineString, Point
from shapely.geometry.base import BaseGeometry

from geolint_core import (
    Finding,
    ResourceBudget,
    ResultProvenance,
    RuleOutcome,
    RuleOutcomeStatus,
    Severity,
    TechnicalFailure,
    ValidationResult,
    Verdict,
    __version__,
)
from geolint_core._contracts import (
    _Boundary,
    _EndpointNearFeatureRule,
    _FieldTypesRule,
    _LayerRule,
    _RequiredColumnsRule,
    _RequiredLayersRule,
    _UniqueValuesRule,
    _ValidationContract,
)
from geolint_core._execution import _ExecutionGuard
from geolint_core._ingestion import (
    _CrsStatus,
    _DeliverySnapshot,
    _FieldSnapshot,
    _LayerSnapshot,
)
from geolint_core._provenance import engine_compatibility
from geolint_core._rule_plan import _Fact, _FactKind, _PlannedRule, _RulePlan

_OBSERVED_VALUE_DISPLAY_BYTES = 512

_LOGICAL_FIELD_TYPES = {
    "boolean": frozenset({("OFTInteger", "OFSTBoolean")}),
    "integer": frozenset(
        {
            ("OFTInteger", "OFSTNone"),
            ("OFTInteger", "OFSTInt16"),
            ("OFTInteger64", "OFSTNone"),
        }
    ),
    "real": frozenset(
        {
            ("OFTReal", "OFSTNone"),
            ("OFTReal", "OFSTFloat32"),
        }
    ),
    "string": frozenset(
        {
            ("OFTString", "OFSTNone"),
            ("OFTWideString", "OFSTNone"),
        }
    ),
    "date": frozenset({("OFTDate", "OFSTNone")}),
    "time": frozenset({("OFTTime", "OFSTNone")}),
    "datetime": frozenset({("OFTDateTime", "OFSTNone")}),
    "binary": frozenset({("OFTBinary", "OFSTNone")}),
}


@dataclass(frozen=True)
class _FindingDraft:
    declaration_index: int
    reference: str
    rule_id: str
    severity: Severity
    suggested_action: str
    sort_key: tuple[bytes, ...]
    message: str
    target: dict[str, object]
    details: dict[str, object]
    diagnostic_geometry: dict[str, object] | None = None


@dataclass(frozen=True)
class _ObservedValue:
    canonical_bytes: bytes
    value_type: str
    display: str
    truncated: bool

    @property
    def is_null(self) -> bool:
        return self.value_type == "null"

    def as_details(self) -> dict[str, object]:
        return {
            "type": self.value_type,
            "display": self.display,
            "truncated": self.truncated,
            "byte_length": len(self.canonical_bytes),
            "sha256": f"sha256:{sha256(self.canonical_bytes).hexdigest()}",
        }


@dataclass(frozen=True)
class _OutcomeDraft:
    status: RuleOutcomeStatus
    root_references: tuple[str, ...] = ()


@dataclass(frozen=True)
class _FactAvailability:
    root_references: tuple[str, ...] = ()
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

    def root_references_for(self, facts: tuple[_Fact, ...]) -> tuple[str, ...]:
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
    delivery_package_bytes: bytes,
    validation_contract_bytes: bytes,
    resource_budget: ResourceBudget,
    guard: _ExecutionGuard | None = None,
) -> ValidationResult:
    available_layers = {layer.name: layer for layer in package_snapshot.layers}
    context = _ExecutionContext(guard=guard)
    finding_drafts: list[_FindingDraft] = []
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

        rule = planned_rule.declaration
        if isinstance(rule, _RequiredLayersRule):
            for layer in rule.layers:
                fact = _Fact(_FactKind.LAYER_PRESENT, (layer,))
                reference = f"{planned_rule.declaration_index}:layer:{layer}"
                if _record_required_fact(
                    context,
                    fact,
                    is_available=layer in available_layers,
                    missing_reference=reference,
                ):
                    continue
                _append_finding_draft(
                    finding_drafts,
                    _FindingDraft(
                        declaration_index=planned_rule.declaration_index,
                        reference=reference,
                        rule_id=rule.rule_id,
                        severity=rule.severity,
                        suggested_action=rule.suggested_action,
                        sort_key=(layer.encode("utf-8"),),
                        message=f"Required layer '{layer}' is missing.",
                        target={"kind": "layer", "layer": layer},
                        details={"layer": layer},
                    ),
                    max_findings=resource_budget.max_findings,
                )
        elif isinstance(rule, _RequiredColumnsRule):
            available_fields = {field.name for field in available_layers[rule.layer].fields}
            for column in rule.columns:
                fact = _Fact(_FactKind.FIELD_PRESENT, (rule.layer, column))
                reference = f"{planned_rule.declaration_index}:field:{column}"
                if _record_required_fact(
                    context,
                    fact,
                    is_available=column in available_fields,
                    missing_reference=reference,
                ):
                    continue
                _append_finding_draft(
                    finding_drafts,
                    _FindingDraft(
                        declaration_index=planned_rule.declaration_index,
                        reference=reference,
                        rule_id=rule.rule_id,
                        severity=rule.severity,
                        suggested_action=rule.suggested_action,
                        sort_key=(rule.layer.encode("utf-8"), column.encode("utf-8")),
                        message=f"Required column '{column}' is missing from layer '{rule.layer}'.",
                        target={"kind": "field", "layer": rule.layer, "field": column},
                        details={"layer": rule.layer, "field": column},
                    ),
                    max_findings=resource_budget.max_findings,
                )
        elif isinstance(rule, _FieldTypesRule):
            field_snapshot = next(
                field for field in available_layers[rule.layer].fields if field.name == rule.field
            )
            actual_type = (field_snapshot.ogr_type, field_snapshot.ogr_subtype)
            if actual_type not in _LOGICAL_FIELD_TYPES[rule.expected_type]:
                _append_finding_draft(
                    finding_drafts,
                    _FindingDraft(
                        declaration_index=planned_rule.declaration_index,
                        reference=(
                            f"{planned_rule.declaration_index}:field_type:{rule.layer}:{rule.field}"
                        ),
                        rule_id=rule.rule_id,
                        severity=rule.severity,
                        suggested_action=rule.suggested_action,
                        sort_key=(rule.layer.encode("utf-8"), rule.field.encode("utf-8")),
                        message=(
                            f"Field '{rule.field}' in layer '{rule.layer}' has source type "
                            f"'{field_snapshot.ogr_type}/{field_snapshot.ogr_subtype}', not "
                            f"expected logical type '{rule.expected_type}'."
                        ),
                        target={"kind": "field", "layer": rule.layer, "field": rule.field},
                        details={
                            "layer": rule.layer,
                            "field": rule.field,
                            "expected_type": rule.expected_type,
                            "actual_ogr_type": field_snapshot.ogr_type,
                            "actual_ogr_subtype": field_snapshot.ogr_subtype,
                        },
                    ),
                    max_findings=resource_budget.max_findings,
                )
        elif isinstance(rule, _UniqueValuesRule):
            _evaluate_unique_values(
                finding_drafts,
                planned_rule,
                rule,
                available_layers[rule.layer],
                expected_crs=contract.expected_crs,
                max_findings=resource_budget.max_findings,
                guard=guard,
            )
        elif isinstance(rule, _LayerRule) and rule.rule_type == "crs_present":
            _evaluate_crs_present(
                context,
                finding_drafts,
                planned_rule,
                rule,
                available_layers[rule.layer],
                max_findings=resource_budget.max_findings,
            )
        elif isinstance(rule, _LayerRule) and rule.rule_type == "crs_matches":
            _evaluate_crs_matches(
                context,
                finding_drafts,
                planned_rule,
                rule,
                available_layers[rule.layer],
                expected_crs=contract.expected_crs,
                max_findings=resource_budget.max_findings,
            )
        elif isinstance(rule, _LayerRule) and rule.rule_type == "geometry_not_empty":
            _evaluate_geometry_not_empty(
                context,
                finding_drafts,
                planned_rule,
                rule,
                available_layers[rule.layer],
                max_findings=resource_budget.max_findings,
            )
        elif isinstance(rule, _LayerRule) and rule.rule_type == "geometry_valid":
            _evaluate_geometry_valid(
                context,
                finding_drafts,
                planned_rule,
                rule,
                available_layers[rule.layer],
                max_findings=resource_budget.max_findings,
            )
        elif isinstance(rule, _LayerRule) and rule.rule_type == "coordinate_range":
            if contract.boundary is None:
                raise AssertionError("coordinate_range requires a Boundary")
            _evaluate_coordinate_range(
                context,
                finding_drafts,
                planned_rule,
                rule,
                available_layers[rule.layer],
                contract.boundary,
                max_findings=resource_budget.max_findings,
            )
        elif isinstance(rule, _LayerRule) and rule.rule_type == "within_boundary":
            if contract.boundary is None:
                raise AssertionError("within_boundary requires a Boundary")
            _evaluate_within_boundary(
                context,
                finding_drafts,
                planned_rule,
                rule,
                available_layers[rule.layer],
                contract.boundary,
                max_findings=resource_budget.max_findings,
            )
        elif isinstance(rule, _EndpointNearFeatureRule):
            _evaluate_endpoint_near_feature(
                context,
                finding_drafts,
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
        outcome_drafts[planned_rule.declaration_index] = _OutcomeDraft(RuleOutcomeStatus.COMPLETED)

    finding_drafts.sort(key=_finding_order_key)
    finding_ids = {
        draft.reference: f"F{index:06d}" for index, draft in enumerate(finding_drafts, start=1)
    }

    findings = tuple(
        Finding(
            finding_id=finding_ids[draft.reference],
            rule_id=draft.rule_id,
            severity=draft.severity,
            message=draft.message,
            suggested_action=draft.suggested_action,
            target=draft.target,
            details=draft.details,
            diagnostic_geometry=draft.diagnostic_geometry,
        )
        for draft in finding_drafts
    )
    rule_outcomes = tuple(
        _finalize_outcome(
            rule,
            outcome_drafts[rule.declaration_index],
            sum(draft.declaration_index == rule.declaration_index for draft in finding_drafts),
            finding_ids,
        )
        for rule in plan.declaration_order
    )
    severity_counts = {
        severity: sum(finding.severity is severity for finding in findings) for severity in Severity
    }
    blocking_count = sum(
        count for severity, count in severity_counts.items() if severity.is_blocking
    )
    not_evaluated_count = sum(
        outcome.status is RuleOutcomeStatus.NOT_EVALUATED for outcome in rule_outcomes
    )

    try:
        engine_build_sha256, compatibility_manifest, compatibility_fingerprint = (
            engine_compatibility()
        )
    except OSError as error:
        raise TechnicalFailure(
            "validation_engine_failed", "The validation engine build could not be identified."
        ) from error
    result = ValidationResult(
        result_schema_version=1,
        verdict=Verdict.PASS if blocking_count == 0 else Verdict.FAIL,
        provenance=ResultProvenance(
            delivery_package_sha256=f"sha256:{sha256(delivery_package_bytes).hexdigest()}",
            validation_contract_sha256=f"sha256:{sha256(validation_contract_bytes).hexdigest()}",
            engine_name="geolint_core",
            engine_version=__version__,
            engine_build_sha256=engine_build_sha256,
            compatibility_manifest=compatibility_manifest,
            compatibility_fingerprint=compatibility_fingerprint,
            details={
                "delivery_package_format": package_snapshot.format,
                "validation_contract_schema_version": contract.schema_version,
                "validation_contract_id": contract.contract_id,
                "validation_contract_version": contract.contract_version,
                "geometry_crs": contract.expected_crs,
            },
        ),
        rule_outcomes=rule_outcomes,
        findings=findings,
        summary={
            "rules_declared": len(rule_outcomes),
            "rules_completed": len(rule_outcomes) - not_evaluated_count,
            "rules_not_evaluated": not_evaluated_count,
            "findings_total": len(findings),
            "findings_blocking": blocking_count,
            "findings_info": severity_counts[Severity.INFO],
            "findings_warning": severity_counts[Severity.WARNING],
            "findings_error": severity_counts[Severity.ERROR],
            "findings_critical": severity_counts[Severity.CRITICAL],
        },
    )
    if guard is not None:
        guard.check()
    return result


def _record_required_fact(
    context: _ExecutionContext,
    fact: _Fact,
    *,
    is_available: bool,
    missing_reference: str,
) -> bool:
    context.record(
        fact,
        _FactAvailability(root_references=() if is_available else (missing_reference,)),
    )
    return is_available


def _evaluate_crs_present(
    context: _ExecutionContext,
    finding_drafts: list[_FindingDraft],
    planned_rule: _PlannedRule,
    rule: _LayerRule,
    layer_snapshot: _LayerSnapshot,
    *,
    max_findings: int,
) -> None:
    geometry = layer_snapshot.geometry
    crs = None if geometry is None else geometry.crs
    reference = f"{planned_rule.declaration_index}:crs:{rule.layer}"
    fact = _Fact(_FactKind.CRS_PRESENT, (rule.layer,))
    if geometry is not None and geometry.crs_status is _CrsStatus.UNUSABLE:
        reason = "unusable"
    elif geometry is not None and geometry.crs_status is _CrsStatus.USABLE and crs is not None:
        try:
            CRS.from_user_input(crs)
        except CRSError:
            reason = "unusable"
        else:
            context.record(fact, _FactAvailability())
            return
    else:
        reason = "missing"

    context.record(fact, _FactAvailability(root_references=(reference,)))
    message = (
        f"Layer '{rule.layer}' has no coordinate reference system."
        if reason == "missing"
        else f"Layer '{rule.layer}' has an unusable coordinate reference system."
    )
    _append_finding_draft(
        finding_drafts,
        _FindingDraft(
            declaration_index=planned_rule.declaration_index,
            reference=reference,
            rule_id=rule.rule_id,
            severity=rule.severity,
            suggested_action=rule.suggested_action,
            sort_key=(rule.layer.encode("utf-8"),),
            message=message,
            target={"kind": "layer", "layer": rule.layer},
            details={"layer": rule.layer, "reason": reason},
        ),
        max_findings=max_findings,
    )


def _evaluate_crs_matches(
    context: _ExecutionContext,
    finding_drafts: list[_FindingDraft],
    planned_rule: _PlannedRule,
    rule: _LayerRule,
    layer_snapshot: _LayerSnapshot,
    *,
    expected_crs: str,
    max_findings: int,
) -> None:
    geometry = layer_snapshot.geometry
    if geometry is None or geometry.crs is None:
        raise AssertionError("crs_matches requires the usable-CRS fact")
    try:
        actual = CRS.from_user_input(geometry.crs)
        expected = CRS.from_user_input(expected_crs)
    except CRSError as error:
        raise TechnicalFailure(
            "validation_engine_failed",
            "The validation engine could not evaluate a usable CRS.",
        ) from error

    reference = f"{planned_rule.declaration_index}:crs_mismatch:{rule.layer}"
    fact = _Fact(_FactKind.CRS_MATCHES, (rule.layer,))
    if actual.equals(expected, ignore_axis_order=True):
        context.record(fact, _FactAvailability())
        return

    context.record(fact, _FactAvailability(root_references=(reference,)))
    actual_identifier = _crs_identifier(actual)
    _append_finding_draft(
        finding_drafts,
        _FindingDraft(
            declaration_index=planned_rule.declaration_index,
            reference=reference,
            rule_id=rule.rule_id,
            severity=rule.severity,
            suggested_action=rule.suggested_action,
            sort_key=(rule.layer.encode("utf-8"),),
            message=(
                f"Layer '{rule.layer}' uses coordinate reference system "
                f"'{actual_identifier}', not expected '{expected_crs}'."
            ),
            target={"kind": "layer", "layer": rule.layer},
            details={
                "layer": rule.layer,
                "actual_crs": actual_identifier,
                "expected_crs": expected_crs,
            },
        ),
        max_findings=max_findings,
    )


def _crs_identifier(crs: CRS) -> str:
    authority = crs.to_authority()
    if authority is not None:
        return f"{authority[0]}:{authority[1]}"
    fingerprint = sha256(crs.to_wkt().encode("utf-8")).hexdigest()
    return f"custom:sha256:{fingerprint}"


def _evaluate_geometry_not_empty(
    context: _ExecutionContext,
    finding_drafts: list[_FindingDraft],
    planned_rule: _PlannedRule,
    rule: _LayerRule,
    layer_snapshot: _LayerSnapshot,
    *,
    max_findings: int,
) -> None:
    fact = _Fact(_FactKind.GEOMETRY_USABLE, (rule.layer,))
    geometry = layer_snapshot.geometry
    if geometry is None:
        reference = f"{planned_rule.declaration_index}:geometry_column:{rule.layer}"
        context.record(fact, _FactAvailability(root_references=(reference,)))
        _append_finding_draft(
            finding_drafts,
            _FindingDraft(
                declaration_index=planned_rule.declaration_index,
                reference=reference,
                rule_id=rule.rule_id,
                severity=rule.severity,
                suggested_action=rule.suggested_action,
                sort_key=(rule.layer.encode("utf-8"),),
                message=f"Layer '{rule.layer}' has no geometry column.",
                target={"kind": "layer", "layer": rule.layer},
                details={"layer": rule.layer, "reason": "missing_geometry_column"},
            ),
            max_findings=max_findings,
        )
        return

    excluded: list[int] = []
    for feature_index, state in enumerate(geometry.states):
        if context.guard is not None:
            context.guard.check()
        if state.is_null:
            reason = "null"
        elif state.is_empty:
            reason = "empty"
        else:
            continue
        excluded.append(feature_index)
        _append_finding_draft(
            finding_drafts,
            _FindingDraft(
                declaration_index=planned_rule.declaration_index,
                reference=f"{planned_rule.declaration_index}:feature:{feature_index}",
                rule_id=rule.rule_id,
                severity=rule.severity,
                suggested_action=rule.suggested_action,
                sort_key=(rule.layer.encode("utf-8"), feature_index.to_bytes(8, "big")),
                message=(f"Feature {feature_index} in layer '{rule.layer}' has {reason} geometry."),
                target={
                    "kind": "feature",
                    "layer": rule.layer,
                    "feature_ref": {"index": feature_index},
                },
                details={"layer": rule.layer, "reason": reason},
            ),
            max_findings=max_findings,
        )
    context.record(fact, _FactAvailability(excluded_feature_indexes=tuple(excluded)))


def _evaluate_geometry_valid(
    context: _ExecutionContext,
    finding_drafts: list[_FindingDraft],
    planned_rule: _PlannedRule,
    rule: _LayerRule,
    layer_snapshot: _LayerSnapshot,
    *,
    max_findings: int,
) -> None:
    geometry = layer_snapshot.geometry
    if geometry is None:
        raise AssertionError("geometry_valid requires the geometry-usable fact")
    excluded: list[int] = []
    for feature_index in context.eligible_feature_indexes(
        planned_rule.requires,
        layer=rule.layer,
        feature_count=layer_snapshot.feature_count,
    ):
        if context.guard is not None:
            context.guard.check()
        state = geometry.states[feature_index]
        if state.is_valid is not False:
            continue
        excluded.append(feature_index)
        _append_finding_draft(
            finding_drafts,
            _FindingDraft(
                declaration_index=planned_rule.declaration_index,
                reference=f"{planned_rule.declaration_index}:feature:{feature_index}",
                rule_id=rule.rule_id,
                severity=rule.severity,
                suggested_action=rule.suggested_action,
                sort_key=(rule.layer.encode("utf-8"), feature_index.to_bytes(8, "big")),
                message=f"Feature {feature_index} in layer '{rule.layer}' has invalid geometry.",
                target={
                    "kind": "feature",
                    "layer": rule.layer,
                    "feature_ref": {"index": feature_index},
                },
                details={
                    "layer": rule.layer,
                    "reason": "invalid",
                    "geometry_type": state.geometry_type,
                    "has_z": state.has_z,
                    "has_m": state.has_m,
                },
            ),
            max_findings=max_findings,
        )
    context.record(
        _Fact(_FactKind.GEOMETRY_VALID, (rule.layer,)),
        _FactAvailability(excluded_feature_indexes=tuple(excluded)),
    )


def _evaluate_coordinate_range(
    context: _ExecutionContext,
    finding_drafts: list[_FindingDraft],
    planned_rule: _PlannedRule,
    rule: _LayerRule,
    layer_snapshot: _LayerSnapshot,
    boundary: _Boundary,
    *,
    max_findings: int,
) -> None:
    geometry_column = layer_snapshot.geometry
    if geometry_column is None:
        raise AssertionError("coordinate_range requires usable geometry")
    min_x, min_y, max_x, max_y = boundary.bbox
    excluded: list[int] = []
    for feature_index in context.eligible_feature_indexes(
        planned_rule.requires, layer=rule.layer, feature_count=layer_snapshot.feature_count
    ):
        if context.guard is not None:
            context.guard.check()
        geometry = cast(BaseGeometry, from_wkb(geometry_column.values[feature_index]))
        out_of_range = next(
            (
                (float(x), float(y))
                for x, y in get_coordinates(geometry)
                if not (min_x <= x <= max_x and min_y <= y <= max_y)
            ),
            None,
        )
        if out_of_range is None:
            continue
        excluded.append(feature_index)
        _append_finding_draft(
            finding_drafts,
            _FindingDraft(
                declaration_index=planned_rule.declaration_index,
                reference=f"{planned_rule.declaration_index}:feature:{feature_index}",
                rule_id=rule.rule_id,
                severity=rule.severity,
                suggested_action=rule.suggested_action,
                sort_key=(rule.layer.encode("utf-8"), feature_index.to_bytes(8, "big")),
                message=(
                    f"Feature {feature_index} in layer '{rule.layer}' has coordinates "
                    "outside the Boundary BBOX."
                ),
                target={
                    "kind": "feature",
                    "layer": rule.layer,
                    "feature_ref": {"index": feature_index},
                },
                details={"layer": rule.layer, "reason": "out_of_range"},
                diagnostic_geometry=(
                    {"type": "Point", "coordinates": out_of_range}
                    if all(isfinite(value) for value in out_of_range)
                    else None
                ),
            ),
            max_findings=max_findings,
        )
    context.record(
        _Fact(_FactKind.COORDINATE_IN_RANGE, (rule.layer,)),
        _FactAvailability(excluded_feature_indexes=tuple(excluded)),
    )


def _evaluate_within_boundary(
    context: _ExecutionContext,
    finding_drafts: list[_FindingDraft],
    planned_rule: _PlannedRule,
    rule: _LayerRule,
    layer_snapshot: _LayerSnapshot,
    boundary: _Boundary,
    *,
    max_findings: int,
) -> None:
    geometry_column = layer_snapshot.geometry
    if geometry_column is None:
        raise AssertionError("within_boundary requires usable geometry")
    for feature_index in context.eligible_feature_indexes(
        planned_rule.requires + planned_rule.optional_requires,
        layer=rule.layer,
        feature_count=layer_snapshot.feature_count,
    ):
        if context.guard is not None:
            context.guard.check()
        geometry = cast(BaseGeometry, from_wkb(geometry_column.values[feature_index]))
        try:
            covered = boundary.geometry.covers(geometry)
        except ShapelyError as error:
            raise TechnicalFailure(
                "validation_engine_failed",
                "The validation engine could not evaluate Boundary containment.",
            ) from error
        if covered:
            continue
        diagnostic: dict[str, object] | None = None
        try:
            outside = geometry.difference(boundary.geometry)
            if not outside.is_empty:
                point = outside.representative_point()
                if isfinite(point.x) and isfinite(point.y):
                    diagnostic = {"type": "Point", "coordinates": (point.x, point.y)}
        except ShapelyError:
            pass
        _append_finding_draft(
            finding_drafts,
            _FindingDraft(
                declaration_index=planned_rule.declaration_index,
                reference=f"{planned_rule.declaration_index}:feature:{feature_index}",
                rule_id=rule.rule_id,
                severity=rule.severity,
                suggested_action=rule.suggested_action,
                sort_key=(rule.layer.encode("utf-8"), feature_index.to_bytes(8, "big")),
                message=(
                    f"Feature {feature_index} in layer '{rule.layer}' extends outside the Boundary."
                ),
                target={
                    "kind": "feature",
                    "layer": rule.layer,
                    "feature_ref": {"index": feature_index},
                },
                details={"layer": rule.layer, "reason": "outside_boundary"},
                diagnostic_geometry=diagnostic,
            ),
            max_findings=max_findings,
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
    finding_drafts: list[_FindingDraft],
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
            _append_finding_draft(
                finding_drafts,
                _FindingDraft(
                    declaration_index=planned_rule.declaration_index,
                    reference=f"{planned_rule.declaration_index}:feature:{feature_index}",
                    rule_id=rule.rule_id,
                    severity=rule.severity,
                    suggested_action=rule.suggested_action,
                    sort_key=(rule.line_layer.encode(), feature_index.to_bytes(8, "big")),
                    message=(
                        f"Feature {feature_index} in layer '{rule.line_layer}' "
                        "has no outer line endpoints."
                    ),
                    target={
                        "kind": "feature",
                        "layer": rule.line_layer,
                        "feature_ref": {"index": feature_index},
                    },
                    details={
                        "reason": reason,
                        "nearest_target_feature_ref": None,
                        "distance_m": None,
                        "max_distance_m": rule.max_distance_m,
                    },
                ),
                max_findings=resource_budget.max_findings,
            )
            continue
        for endpoint_index, endpoint in enumerate(endpoints):
            batch.append((feature_index, endpoint_index, endpoint))
            if len(batch) == batch_size:
                rule_candidate_pairs += _evaluate_endpoint_batch(
                    context,
                    finding_drafts,
                    planned_rule,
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
            finding_drafts,
            planned_rule,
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
    finding_drafts: list[_FindingDraft],
    planned_rule: _PlannedRule,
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
        _append_finding_draft(
            finding_drafts,
            _FindingDraft(
                declaration_index=planned_rule.declaration_index,
                reference=f"{planned_rule.declaration_index}:feature:{feature_index}:endpoint:{endpoint_index}",
                rule_id=rule.rule_id,
                severity=rule.severity,
                suggested_action=rule.suggested_action,
                sort_key=(
                    rule.line_layer.encode(),
                    feature_index.to_bytes(8, "big"),
                    endpoint_index.to_bytes(8, "big"),
                ),
                message=(
                    f"Endpoint {endpoint_index} of feature {feature_index} in layer "
                    f"'{rule.line_layer}' is not within {rule.max_distance_m} metres "
                    f"of an eligible feature in layer '{rule.target_layer}'."
                ),
                target={
                    "kind": "feature",
                    "layer": rule.line_layer,
                    "feature_ref": {"index": feature_index},
                },
                details={
                    "endpoint": endpoint,
                    "nearest_target_feature_ref": (
                        {"index": nearest_index} if nearest_index is not None else None
                    ),
                    "distance_m": distance_m,
                    "max_distance_m": rule.max_distance_m,
                },
                diagnostic_geometry={"type": "Point", "coordinates": endpoint},
            ),
            max_findings=resource_budget.max_findings,
        )
    return pair_count


def _evaluate_unique_values(
    finding_drafts: list[_FindingDraft],
    planned_rule: _PlannedRule,
    rule: _UniqueValuesRule,
    layer_snapshot: _LayerSnapshot,
    *,
    expected_crs: str,
    max_findings: int,
    guard: _ExecutionGuard | None = None,
) -> None:
    field_snapshot = next(field for field in layer_snapshot.fields if field.name == rule.field)
    diagnostic_transformer = _diagnostic_transformer(layer_snapshot, expected_crs)
    value_members: dict[bytes, list[tuple[int, _ObservedValue]]] = {}
    rejected_nulls: list[tuple[int, _ObservedValue]] = []
    for feature_index, value in enumerate(field_snapshot.values):
        if guard is not None:
            guard.check()
        observed_value = _observed_source_value(field_snapshot, value)
        if observed_value is None:
            if rule.null_policy == "reject":
                rejected_nulls.append((feature_index, _observed_null()))
            continue
        value_members.setdefault(observed_value.canonical_bytes, []).append(
            (feature_index, observed_value)
        )

    duplicate_members = (
        member for members in value_members.values() if len(members) > 1 for member in members
    )
    for feature_index, observed_value in sorted(
        (*rejected_nulls, *duplicate_members),
        key=lambda member: member[0],
    ):
        if guard is not None:
            guard.check()
        message = (
            f"Field '{rule.field}' in layer '{rule.layer}' contains a rejected null value."
            if observed_value.is_null
            else f"Field '{rule.field}' in layer '{rule.layer}' contains a duplicate value."
        )
        _append_finding_draft(
            finding_drafts,
            _FindingDraft(
                declaration_index=planned_rule.declaration_index,
                reference=f"{planned_rule.declaration_index}:feature:{feature_index}",
                rule_id=rule.rule_id,
                severity=rule.severity,
                suggested_action=rule.suggested_action,
                sort_key=(
                    rule.layer.encode("utf-8"),
                    rule.field.encode("utf-8"),
                    feature_index.to_bytes(8, "big"),
                ),
                message=message,
                target={
                    "kind": "feature",
                    "layer": rule.layer,
                    "feature_ref": {"index": feature_index},
                },
                details={
                    "layer": rule.layer,
                    "field": rule.field,
                    "observed_value": observed_value.as_details(),
                },
                diagnostic_geometry=_safe_representative_point(
                    layer_snapshot,
                    feature_index,
                    transformer=diagnostic_transformer,
                ),
            ),
            max_findings=max_findings,
        )


def _observed_source_value(
    field_snapshot: _FieldSnapshot,
    value: object,
) -> _ObservedValue | None:
    if _is_null(value):
        return None

    ogr_type = field_snapshot.ogr_type
    if ogr_type == "OFTInteger" and field_snapshot.ogr_subtype == "OFSTBoolean":
        value_type = "boolean"
        display = "true" if bool(value) else "false"
        payload = display.encode("ascii")
    elif ogr_type in {"OFTInteger", "OFTInteger64"}:
        value_type = "integer"
        display = str(int(cast(SupportsInt, value)))
        payload = display.encode("ascii")
    elif ogr_type == "OFTReal":
        value_type = "real"
        real_value = float(cast(SupportsFloat, value))
        if not isfinite(real_value):
            display = "Infinity" if real_value > 0 else "-Infinity"
        else:
            display = repr(0.0 if real_value == 0.0 else real_value)
        payload = display.encode("ascii")
    elif ogr_type in {"OFTString", "OFTWideString"}:
        if not isinstance(value, str):
            raise TechnicalFailure(
                "delivery_package_unreadable",
                "Delivery Package field value has an invalid source representation.",
            )
        value_type = "string"
        display = value
        payload = value.encode("utf-8")
    elif ogr_type == "OFTDate":
        value_type = "date"
        display = str(value)
        payload = display.encode("ascii")
    elif ogr_type == "OFTTime":
        value_type = "time"
        display = value.isoformat() if hasattr(value, "isoformat") else str(value)
        payload = display.encode("ascii")
    elif ogr_type == "OFTDateTime":
        value_type = "datetime"
        display = str(value)
        payload = display.encode("ascii")
    elif ogr_type == "OFTBinary":
        if not isinstance(value, bytes | bytearray | memoryview):
            raise TechnicalFailure(
                "delivery_package_unreadable",
                "Delivery Package field value has an invalid source representation.",
            )
        value_type = "binary"
        payload = bytes(value)
        display = payload.hex()
    else:
        raise TechnicalFailure(
            "delivery_package_unreadable",
            f"Field type '{ogr_type}' cannot be evaluated for exact unique values.",
        )

    canonical_bytes = value_type.encode("ascii") + b":" + payload
    return _observed_value(value_type, display, canonical_bytes)


def _is_null(value: object) -> bool:
    if value is None:
        return True
    if isinstance(value, np.datetime64):
        return bool(np.isnat(value))
    if isinstance(value, np.floating):
        return bool(np.isnan(value))
    return False


def _observed_null() -> _ObservedValue:
    canonical_bytes = b"null"
    return _observed_value("null", "null", canonical_bytes)


def _observed_value(
    value_type: str,
    display: str,
    canonical_bytes: bytes,
) -> _ObservedValue:
    display_bytes = display.encode("utf-8")
    bounded_display_bytes = display_bytes[:_OBSERVED_VALUE_DISPLAY_BYTES]
    bounded_display = bounded_display_bytes.decode("utf-8", errors="ignore")
    return _ObservedValue(
        canonical_bytes=canonical_bytes,
        value_type=value_type,
        display=bounded_display,
        truncated=len(display_bytes) > len(bounded_display.encode("utf-8")),
    )


def _safe_representative_point(
    layer_snapshot: _LayerSnapshot,
    feature_index: int,
    *,
    transformer: Transformer | None,
) -> dict[str, object] | None:
    geometry_column = layer_snapshot.geometry
    if geometry_column is None or transformer is None:
        return None
    state = geometry_column.states[feature_index]
    if state.is_null or state.is_empty is not False or state.is_valid is not True:
        return None

    try:
        geometry = cast(BaseGeometry, from_wkb(geometry_column.values[feature_index]))
        representative_point = geometry.representative_point()
        x, y = transformer.transform(representative_point.x, representative_point.y)
    except ProjError, ShapelyError, TypeError, ValueError:
        return None
    if not isfinite(x) or not isfinite(y):
        return None
    return {"type": "Point", "coordinates": (x, y)}


def _diagnostic_transformer(
    layer_snapshot: _LayerSnapshot,
    expected_crs: str,
) -> Transformer | None:
    geometry_column = layer_snapshot.geometry
    if geometry_column is None or geometry_column.crs is None:
        return None
    try:
        return Transformer.from_crs(
            CRS.from_user_input(geometry_column.crs),
            CRS.from_user_input(expected_crs),
            always_xy=True,
        )
    except CRSError, ProjError:
        return None


def _append_finding_draft(
    finding_drafts: list[_FindingDraft],
    draft: _FindingDraft,
    *,
    max_findings: int,
) -> None:
    if len(finding_drafts) >= max_findings:
        raise TechnicalFailure(
            "validation_work_limit_exceeded",
            "Validation exceeds the configured Finding limit.",
        )
    finding_drafts.append(draft)


def _finalize_outcome(
    rule: _PlannedRule,
    draft: _OutcomeDraft,
    finding_count: int,
    finding_ids: dict[str, str],
) -> RuleOutcome:
    if draft.status is RuleOutcomeStatus.COMPLETED:
        return RuleOutcome(
            rule_id=rule.declaration.rule_id,
            status=draft.status,
            finding_count=finding_count,
        )
    return RuleOutcome(
        rule_id=rule.declaration.rule_id,
        status=draft.status,
        root_blocking_finding_ids=tuple(
            sorted(
                {finding_ids[reference] for reference in draft.root_references},
                key=lambda finding_id: int(finding_id[1:]),
            )
        ),
    )


def _finding_order_key(draft: _FindingDraft) -> tuple[object, ...]:
    target = draft.target
    kind = cast(str, target["kind"])
    kind_order = {"package": 0, "layer": 1, "field": 2, "feature": 3}
    feature_ref = cast(dict[str, int], target["feature_ref"]) if kind == "feature" else None
    details = _canonical_detail_bytes(draft.details)
    return (
        draft.declaration_index,
        kind_order[kind],
        cast(str, target.get("layer", "")).encode("utf-8"),
        cast(str, target.get("field", "")).encode("utf-8"),
        feature_ref["index"] if feature_ref is not None else -1,
        details,
        draft.message.encode("utf-8"),
        draft.sort_key,
    )


def _canonical_detail_bytes(value: object) -> bytes:
    if value is None:
        return b"null"
    if isinstance(value, bool):
        return b"true" if value else b"false"
    if isinstance(value, int):
        return str(value).encode("ascii")
    if isinstance(value, float):
        if not isfinite(value):
            raise TechnicalFailure(
                "validation_engine_failed", "The validation engine produced a non-finite value."
            )
        if value == 0.0:
            return b"0"
        decimal = Decimal(repr(value))
        if 1e-6 <= abs(value) < 1e21:
            fixed = format(decimal, "f")
            if "." in fixed:
                fixed = fixed.rstrip("0").rstrip(".")
            return fixed.encode("ascii")
        mantissa, exponent = format(decimal.normalize(), "e").split("e")
        return f"{mantissa}e{int(exponent):+d}".encode("ascii")
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False).encode("utf-8")
    if isinstance(value, tuple | list):
        return b"[" + b",".join(_canonical_detail_bytes(item) for item in value) + b"]"
    if isinstance(value, Mapping):
        members = (
            _canonical_detail_bytes(key) + b":" + _canonical_detail_bytes(item)
            for key, item in sorted(value.items(), key=lambda pair: pair[0].encode("utf-8"))
        )
        return b"{" + b",".join(members) + b"}"
    raise TechnicalFailure(
        "validation_engine_failed", "The validation engine produced an unsupported detail value."
    )


def _rule_type(rule: _PlannedRule) -> str:
    declaration = rule.declaration
    if isinstance(declaration, _RequiredLayersRule):
        return "required_layers"
    if isinstance(declaration, _RequiredColumnsRule):
        return "required_columns"
    if isinstance(declaration, _FieldTypesRule):
        return "field_types"
    if isinstance(declaration, _UniqueValuesRule):
        return "unique_values"
    if isinstance(declaration, _LayerRule):
        return declaration.rule_type
    if isinstance(declaration, _EndpointNearFeatureRule):
        return "endpoint_near_feature"
    raise AssertionError("sealed Rule declaration type is unknown")
