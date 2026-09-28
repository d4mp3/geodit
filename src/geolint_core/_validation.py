from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256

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
    _EndpointNearFeatureRule,
    _FieldTypesRule,
    _LayerRule,
    _RequiredColumnsRule,
    _RequiredLayersRule,
    _UniqueValuesRule,
    _ValidationContract,
)
from geolint_core._ingestion import _DeliverySnapshot
from geolint_core._rule_plan import _Fact, _FactKind, _PlannedRule, _RulePlan

_ENGINE_COMPATIBILITY_FINGERPRINT = sha256(f"geolint_core:{__version__}".encode()).hexdigest()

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
    target: dict[str, str]
    details: dict[str, str]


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
    facts: dict[_Fact, _FactAvailability] = field(default_factory=dict)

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
) -> ValidationResult:
    available_layers = {layer.name: layer for layer in package_snapshot.layers}
    context = _ExecutionContext()
    finding_drafts: list[_FindingDraft] = []
    outcome_drafts: dict[int, _OutcomeDraft] = {}

    for planned_rule in plan.execution_order:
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
        else:
            raise TechnicalFailure(
                "validation_engine_unimplemented",
                f"Rule type '{_rule_type(planned_rule)}' is not implemented yet.",
            )
        outcome_drafts[planned_rule.declaration_index] = _OutcomeDraft(RuleOutcomeStatus.COMPLETED)

    finding_drafts.sort(
        key=lambda draft: (
            draft.declaration_index,
            draft.sort_key,
        )
    )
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

    return ValidationResult(
        result_schema_version=1,
        verdict=Verdict.PASS if blocking_count == 0 else Verdict.FAIL,
        provenance=ResultProvenance(
            delivery_package_sha256=f"sha256:{sha256(delivery_package_bytes).hexdigest()}",
            validation_contract_sha256=f"sha256:{sha256(validation_contract_bytes).hexdigest()}",
            engine_version=__version__,
            compatibility_fingerprint=_ENGINE_COMPATIBILITY_FINGERPRINT,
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
            finding_ids[reference] for reference in draft.root_references
        ),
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
