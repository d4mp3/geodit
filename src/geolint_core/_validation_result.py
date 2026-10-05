from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields
from math import isfinite
from types import MappingProxyType

from geolint_core._errors import InvalidValidationRequestError
from geolint_core._rule_outcome import RuleOutcomeStatus
from geolint_core._severity import Severity
from geolint_core._verdict import Verdict


@dataclass(frozen=True)
class ResultProvenance:
    """Deterministic evidence identifying the inputs and compatible engine."""

    dataset_artifact_sha256: str
    dataset_artifact_format: str
    validation_contract_sha256: str
    validation_contract_id: str
    validation_contract_version: str
    validation_contract_schema_version: int
    geometry_crs: str
    engine_name: str
    engine_version: str
    engine_build_sha256: str
    compatibility_manifest: Mapping[str, object]
    compatibility_fingerprint: str

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "compatibility_manifest", _freeze_mapping(self.compatibility_manifest)
        )


@dataclass(frozen=True)
class DatasetTarget:
    """A Finding about the Dataset as a whole."""


@dataclass(frozen=True)
class LayerTarget:
    """A Finding about one Layer."""

    layer: str


@dataclass(frozen=True)
class FieldTarget:
    """A Finding about one field of a Layer."""

    layer: str
    field: str


@dataclass(frozen=True)
class FeatureTarget:
    """A Finding about one feature, identified by its index within its Layer."""

    layer: str
    index: int


type FindingTarget = DatasetTarget | LayerTarget | FieldTarget | FeatureTarget


@dataclass(frozen=True)
class Point:
    """A diagnostic point in the expected CRS of the Validation Contract."""

    x: float
    y: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "x", _finite(self.x))
        object.__setattr__(self, "y", _finite(self.y))


@dataclass(frozen=True)
class Finding:
    """One atomic validation observation.

    Details hold JSON-compatible values, except that a field's source type stays a SourceType.
    """

    finding_id: str
    rule_id: str
    severity: Severity
    message: str
    suggested_action: str
    target: FindingTarget
    details: Mapping[str, object]
    diagnostic_geometry: Point | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "details", _freeze_mapping(self.details))


@dataclass(frozen=True)
class RuleOutcome:
    """Outcome for one Rule declared by the Validation Contract."""

    rule_id: str
    status: RuleOutcomeStatus
    finding_count: int = 0
    root_blocking_finding_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if (
            isinstance(self.finding_count, bool)
            or not isinstance(self.finding_count, int)
            or self.finding_count < 0
        ):
            raise InvalidValidationRequestError(
                "invalid_rule_outcome",
                "Rule Outcome finding_count must be a non-negative integer.",
                details={"field": "finding_count", "value": self.finding_count},
            )
        object.__setattr__(
            self,
            "root_blocking_finding_ids",
            tuple(self.root_blocking_finding_ids),
        )


@dataclass(frozen=True)
class ResultSummary:
    """Counts of the declared Rules and of the Findings in a Validation Result."""

    rules_declared: int
    rules_completed: int
    rules_not_evaluated: int
    findings_total: int
    findings_blocking: int
    findings_info: int
    findings_warning: int
    findings_error: int
    findings_critical: int


@dataclass(frozen=True)
class ValidationResult:
    """Immutable outcome of a completed validation."""

    verdict: Verdict
    provenance: ResultProvenance
    rule_outcomes: tuple[RuleOutcome, ...]
    findings: tuple[Finding, ...]
    summary: ResultSummary

    def __post_init__(self) -> None:
        object.__setattr__(self, "rule_outcomes", tuple(self.rule_outcomes))
        object.__setattr__(self, "findings", tuple(self.findings))
        _check_rule_coverage(self.rule_outcomes, self.findings)
        _check_rule_outcomes(self.rule_outcomes, self.findings)
        expected = summarize(self.rule_outcomes, self.findings)
        if (self.verdict is Verdict.FAIL) != (expected.findings_blocking > 0):
            raise InvalidValidationRequestError(
                "inconsistent_verdict",
                "The Verdict must be FAIL exactly when a Finding is blocking.",
                details={
                    "verdict": self.verdict.value,
                    "findings_blocking": expected.findings_blocking,
                },
            )
        for count in fields(ResultSummary):
            value, expected_value = (
                getattr(self.summary, count.name),
                getattr(expected, count.name),
            )
            if value != expected_value:
                raise InvalidValidationRequestError(
                    "inconsistent_summary",
                    "Summary counts must match the Rule Outcomes and Findings.",
                    details={"field": count.name, "value": value, "expected": expected_value},
                )


def _check_rule_coverage(
    rule_outcomes: tuple[RuleOutcome, ...], findings: tuple[Finding, ...]
) -> None:
    # A result does not carry its Validation Contract, so its Rule Outcomes stand for the
    # declared Rules, and certified Finding order, which sorts by declaration first, is the
    # only other witness of their order.
    positions: dict[str, int] = {}
    for position, outcome in enumerate(rule_outcomes):
        if outcome.rule_id in positions:
            raise InvalidValidationRequestError(
                "duplicate_rule_outcome",
                "Rule Outcomes must name each declared Rule exactly once.",
                details={"rule_id": outcome.rule_id},
            )
        positions[outcome.rule_id] = position
    previous_position = 0
    for finding in findings:
        rule_position = positions.get(finding.rule_id)
        if rule_position is None:
            raise InvalidValidationRequestError(
                "undeclared_finding_rule",
                "Every Finding must belong to a Rule with a Rule Outcome.",
                details={"finding_id": finding.finding_id, "rule_id": finding.rule_id},
            )
        if rule_position < previous_position:
            raise InvalidValidationRequestError(
                "finding_out_of_declaration_order",
                "Findings must follow the declaration order of their Rules.",
                details={"finding_id": finding.finding_id, "rule_id": finding.rule_id},
            )
        previous_position = rule_position


def _check_rule_outcomes(
    rule_outcomes: tuple[RuleOutcome, ...], findings: tuple[Finding, ...]
) -> None:
    findings_per_rule = Counter(finding.rule_id for finding in findings)
    blocking_ids = {finding.finding_id for finding in findings if finding.severity.is_blocking}
    for outcome in rule_outcomes:
        if outcome.finding_count != findings_per_rule[outcome.rule_id]:
            raise InvalidValidationRequestError(
                "inconsistent_finding_count",
                "A Rule Outcome's finding_count must match its Findings.",
                details={
                    "rule_id": outcome.rule_id,
                    "finding_count": outcome.finding_count,
                    "expected": findings_per_rule[outcome.rule_id],
                },
            )
        for finding_id in outcome.root_blocking_finding_ids:
            if finding_id not in blocking_ids:
                raise InvalidValidationRequestError(
                    "unknown_root_blocking_finding",
                    "Root-blocking Finding IDs must name blocking Findings of the result.",
                    details={"rule_id": outcome.rule_id, "finding_id": finding_id},
                )


def summarize(rule_outcomes: Sequence[RuleOutcome], findings: Sequence[Finding]) -> ResultSummary:
    severities = Counter(finding.severity for finding in findings)
    not_evaluated = sum(
        outcome.status is RuleOutcomeStatus.NOT_EVALUATED for outcome in rule_outcomes
    )
    return ResultSummary(
        rules_declared=len(rule_outcomes),
        rules_completed=len(rule_outcomes) - not_evaluated,
        rules_not_evaluated=not_evaluated,
        findings_total=len(findings),
        findings_blocking=sum(
            count for severity, count in severities.items() if severity.is_blocking
        ),
        findings_info=severities[Severity.INFO],
        findings_warning=severities[Severity.WARNING],
        findings_error=severities[Severity.ERROR],
        findings_critical=severities[Severity.CRITICAL],
    )


def _freeze_mapping(value: Mapping[str, object]) -> Mapping[str, object]:
    return MappingProxyType({key: _freeze_value(item) for key, item in value.items()})


def _freeze_value(value: object) -> object:
    if isinstance(value, Mapping):
        return _freeze_mapping(value)
    if isinstance(value, tuple | list):
        return tuple(_freeze_value(item) for item in value)
    if isinstance(value, float):
        return _finite(value)
    return value


def _finite(value: float) -> float:
    if not isfinite(value):
        raise InvalidValidationRequestError(
            "invalid_result_value", "Validation Result values must be finite."
        )
    return 0.0 if value == 0.0 else value
