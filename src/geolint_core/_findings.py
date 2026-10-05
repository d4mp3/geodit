from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, assert_never, final

from geolint_core._result_schema import finding_details_json
from geolint_core._severity import Severity
from geolint_core._technical_failure import engine_operation_failed
from geolint_core._validation_result import (
    DatasetTarget,
    FeatureTarget,
    FieldTarget,
    Finding,
    FindingTarget,
    LayerTarget,
    Point,
)

# Planning imports the Rule Type registry, so importing the plan at runtime would be circular.
if TYPE_CHECKING:
    from geolint_core._metering import _Meter
    from geolint_core._validation_contract._plan import _PlannedRule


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
    target: FindingTarget
    sort_key: tuple[bytes, ...]
    message: str
    details: dict[str, object]
    diagnostic_point: tuple[float, float] | None


class _FindingsCollector:
    def __init__(self, meter: _Meter) -> None:
        self._meter = meter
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
                    target=draft.target,
                    details=draft.details,
                    diagnostic_geometry=(
                        None if draft.diagnostic_point is None else Point(*draft.diagnostic_point)
                    ),
                )
                for handle, draft in ordered
            ),
            finding_ids=finding_ids,
            finding_counts=Counter(draft.declaration_index for draft in self._drafts.values()),
        )

    def add(self, draft: _Draft) -> _FindingHandle:
        self._meter.charge_finding()
        handle = _FindingHandle()
        self._drafts[handle] = draft
        return handle


class _RuleFindings:
    def __init__(self, collector: _FindingsCollector, rule: _PlannedRule) -> None:
        self._collector = collector
        self._rule = rule

    def emit(
        self,
        target: FindingTarget,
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
                details=details,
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


def _default_sort_key(target: FindingTarget) -> tuple[bytes, ...]:
    match target:
        case DatasetTarget():
            return ()
        case LayerTarget(layer=layer):
            return (layer.encode("utf-8"),)
        case FieldTarget(layer=layer, field=field):
            return (layer.encode("utf-8"), field.encode("utf-8"))
        case FeatureTarget(layer=layer, index=index):
            return (layer.encode("utf-8"), index.to_bytes(8, "big"))
        case _:
            assert_never(target)


def _order_key(draft: _Draft) -> tuple[object, ...]:
    """Certified Finding order; any change alters Finding IDs."""
    target = draft.target
    match target:
        case DatasetTarget():
            kind_order, layer, field, feature_index = 0, "", "", -1
        case LayerTarget(layer=layer):
            kind_order, field, feature_index = 1, "", -1
        case FieldTarget(layer=layer, field=field):
            kind_order, feature_index = 2, -1
        case FeatureTarget(layer=layer, index=feature_index):
            kind_order, field = 3, ""
        case _:
            assert_never(target)
    try:
        details = finding_details_json(draft.details)
    except (TypeError, ValueError, UnicodeError) as error:
        raise engine_operation_failed("finding_details") from error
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
