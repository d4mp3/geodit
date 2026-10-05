from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite
from types import MappingProxyType

from geolint_core._errors import InvalidValidationRequestError
from geolint_core._rule_outcome import RuleOutcomeStatus
from geolint_core._severity import Severity
from geolint_core._verdict import Verdict


@dataclass(frozen=True)
class ResultProvenance:
    """Deterministic evidence identifying the inputs and compatible engine."""

    delivery_package_sha256: str
    delivery_package_format: str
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
