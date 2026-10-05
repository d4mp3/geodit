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
    validation_contract_sha256: str
    engine_name: str
    engine_version: str
    engine_build_sha256: str
    compatibility_manifest: Mapping[str, object]
    compatibility_fingerprint: str
    details: Mapping[str, object]

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "compatibility_manifest", _freeze_mapping(self.compatibility_manifest)
        )
        object.__setattr__(self, "details", _freeze_mapping(self.details))


@dataclass(frozen=True)
class Finding:
    """One atomic validation observation."""

    finding_id: str
    rule_id: str
    severity: Severity
    message: str
    suggested_action: str
    target: Mapping[str, object]
    details: Mapping[str, object]
    diagnostic_geometry: Mapping[str, object] | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "target", _freeze_mapping(self.target))
        object.__setattr__(self, "details", _freeze_mapping(self.details))
        if self.diagnostic_geometry is not None:
            object.__setattr__(
                self,
                "diagnostic_geometry",
                _freeze_mapping(self.diagnostic_geometry),
            )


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
class ValidationResult:
    """Immutable outcome of a completed validation."""

    result_schema_version: int
    verdict: Verdict
    provenance: ResultProvenance
    rule_outcomes: tuple[RuleOutcome, ...]
    findings: tuple[Finding, ...]
    summary: Mapping[str, int]

    def __post_init__(self) -> None:
        object.__setattr__(self, "rule_outcomes", tuple(self.rule_outcomes))
        object.__setattr__(self, "findings", tuple(self.findings))
        object.__setattr__(self, "summary", MappingProxyType(dict(self.summary)))


def _freeze_mapping(value: Mapping[str, object]) -> Mapping[str, object]:
    return MappingProxyType({key: _freeze_value(item) for key, item in value.items()})


def _freeze_value(value: object) -> object:
    if isinstance(value, Mapping):
        return _freeze_mapping(value)
    if isinstance(value, tuple | list):
        return tuple(_freeze_value(item) for item in value)
    if isinstance(value, float):
        if not isfinite(value):
            raise InvalidValidationRequestError(
                "invalid_result_value", "Validation Result values must be finite."
            )
        return 0.0 if value == 0.0 else value
    return value
