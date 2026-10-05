from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, assert_never, final

from geolint_core._canonical_json import canonical_json_bytes
from geolint_core._dataset import _SourceType
from geolint_core._severity import Severity
from geolint_core._technical_failure import TechnicalFailure
from geolint_core._validation_result import Finding

# Rule Type modules import Finding targets from here, and planning imports the Rule
# Type registry, so importing the plan at runtime would be circular.
if TYPE_CHECKING:
    from geolint_core._validation_contract._plan import _PlannedRule


@dataclass(frozen=True)
class _DatasetTarget:
    pass


@dataclass(frozen=True)
class _LayerTarget:
    layer: str


@dataclass(frozen=True)
class _FieldTarget:
    layer: str
    field: str


@dataclass(frozen=True)
class _FeatureTarget:
    layer: str
    index: int
    # A part, such as an endpoint index, only distinguishes Findings in the order key;
    # result schema version 1 serialises the feature reference without it.
    part: int | None = None


_FindingTarget = _DatasetTarget | _LayerTarget | _FieldTarget | _FeatureTarget


@final
class _FindingHandle:
    """Opaque reference to an emitted Finding, resolvable to its ID only after ordering."""

    __slots__ = ()


@dataclass(frozen=True)
class _Draft:
    declaration_index: int
    rule_id: str
    severity: Severity
    suggested_action: str
    target: _FindingTarget
    sort_key: tuple[bytes, ...]
    message: str
    details: dict[str, object]
    diagnostic_point: tuple[float, float] | None


class _FindingsCollector:
    def __init__(self, *, max_findings: int) -> None:
        self._max_findings = max_findings
        self._drafts: dict[_FindingHandle, _Draft] = {}

    def for_rule(self, rule: _PlannedRule) -> _RuleFindings:
        return _RuleFindings(self, rule)

    def collect(self) -> _CollectedFindings:
        ordered = sorted(self._drafts.items(), key=lambda item: _order_key(item[1]))
        finding_ids = {
            handle: f"F{position:06d}" for position, (handle, _) in enumerate(ordered, start=1)
        }
        return _CollectedFindings(
            findings=tuple(
                Finding(
                    finding_id=finding_ids[handle],
                    rule_id=draft.rule_id,
                    severity=draft.severity,
                    message=draft.message,
                    suggested_action=draft.suggested_action,
                    target=_target_json(draft.target),
                    details=draft.details,
                    diagnostic_geometry=(
                        None
                        if draft.diagnostic_point is None
                        else {"type": "Point", "coordinates": draft.diagnostic_point}
                    ),
                )
                for handle, draft in ordered
            ),
            finding_ids=finding_ids,
            finding_counts=Counter(draft.declaration_index for draft in self._drafts.values()),
        )

    def add(self, draft: _Draft) -> _FindingHandle:
        # The budget is checked before admitting each Finding, so the Technical Failure
        # fires on the first Finding beyond the limit, wherever its Rule is in the plan.
        if len(self._drafts) >= self._max_findings:
            raise TechnicalFailure(
                "validation_work_limit_exceeded",
                "Validation exceeds the configured Finding limit.",
            )
        handle = _FindingHandle()
        self._drafts[handle] = draft
        return handle


class _RuleFindings:
    def __init__(self, collector: _FindingsCollector, rule: _PlannedRule) -> None:
        self._collector = collector
        self._rule = rule

    def emit(
        self,
        target: _FindingTarget,
        message: str,
        details: dict[str, object],
        diagnostic_point: tuple[float, float] | None = None,
        *,
        sort_key: tuple[bytes, ...] | None = None,
    ) -> _FindingHandle:
        header = self._rule.declaration.header
        return self._collector.add(
            _Draft(
                declaration_index=self._rule.declaration_index,
                rule_id=header.rule_id,
                severity=header.severity,
                suggested_action=header.suggested_action,
                target=target,
                sort_key=_default_sort_key(target) if sort_key is None else sort_key,
                message=message,
                details=_schema_v1_details(details),
                diagnostic_point=diagnostic_point,
            )
        )


@dataclass(frozen=True)
class _CollectedFindings:
    findings: tuple[Finding, ...]
    finding_ids: Mapping[_FindingHandle, str]
    finding_counts: Mapping[int, int]

    def finding_count(self, declaration_index: int) -> int:
        return self.finding_counts.get(declaration_index, 0)

    def ids_of(self, handles: Iterable[_FindingHandle]) -> tuple[str, ...]:
        return tuple(
            sorted(
                {self.finding_ids[handle] for handle in handles},
                key=lambda finding_id: int(finding_id[1:]),
            )
        )


def _target_json(target: _FindingTarget) -> dict[str, object]:
    match target:
        case _DatasetTarget():
            return {"kind": "package"}
        case _LayerTarget(layer=layer):
            return {"kind": "layer", "layer": layer}
        case _FieldTarget(layer=layer, field=field):
            return {"kind": "field", "layer": layer, "field": field}
        case _FeatureTarget(layer=layer, index=index):
            return {"kind": "feature", "layer": layer, "feature_ref": {"index": index}}
        case _:
            assert_never(target)


def _schema_v1_details(details: dict[str, object]) -> dict[str, object]:
    """Rules report a field's source type as `actual_source_type`; result schema version 1
    certifies it under OGR type and subtype keys."""
    source_type = details.get("actual_source_type")
    if not isinstance(source_type, _SourceType):
        return details
    return {key: value for key, value in details.items() if key != "actual_source_type"} | {
        "actual_ogr_type": source_type.name,
        "actual_ogr_subtype": source_type.subtype,
    }


def _default_sort_key(target: _FindingTarget) -> tuple[bytes, ...]:
    match target:
        case _DatasetTarget():
            return ()
        case _LayerTarget(layer=layer):
            return (layer.encode("utf-8"),)
        case _FieldTarget(layer=layer, field=field):
            return (layer.encode("utf-8"), field.encode("utf-8"))
        case _FeatureTarget(layer=layer, index=index, part=part):
            key = (layer.encode("utf-8"), index.to_bytes(8, "big"))
            return key if part is None else (*key, part.to_bytes(8, "big"))
        case _:
            assert_never(target)


def _order_key(draft: _Draft) -> tuple[object, ...]:
    """Certified Finding order of result schema version 1; any change alters Finding IDs."""
    target = draft.target
    match target:
        case _DatasetTarget():
            kind_order, layer, field, feature_index = 0, "", "", -1
        case _LayerTarget(layer=layer):
            kind_order, field, feature_index = 1, "", -1
        case _FieldTarget(layer=layer, field=field):
            kind_order, feature_index = 2, -1
        case _FeatureTarget(layer=layer, index=feature_index):
            kind_order, field = 3, ""
        case _:
            assert_never(target)
    try:
        details = canonical_json_bytes(draft.details)
    except (TypeError, ValueError, UnicodeError) as error:
        raise TechnicalFailure(
            "validation_engine_failed", "The validation engine produced an invalid detail value."
        ) from error
    return (
        draft.declaration_index,
        kind_order,
        layer.encode("utf-8"),
        field.encode("utf-8"),
        feature_index,
        details,
        draft.message.encode("utf-8"),
        draft.sort_key,
    )
