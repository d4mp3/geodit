"""Deterministic validation engine shared by GeoLint CLI and workers."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, fields
from enum import StrEnum
from math import isfinite
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal, Protocol

if TYPE_CHECKING:
    from geolint_core._contracts import _ValidationContract
    from geolint_core._rule_plan import _RulePlan

__version__ = "0.1.0"


class Verdict(StrEnum):
    """Compliance conclusion for a completed Validation Result."""

    PASS = "pass"
    FAIL = "fail"


class Severity(StrEnum):
    """Finding severity emitted by a validation Rule."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"

    @property
    def is_blocking(self) -> bool:
        """Return whether a Finding with this severity makes the Verdict FAIL."""

        if self in (Severity.INFO, Severity.WARNING):
            return False
        if self in (Severity.ERROR, Severity.CRITICAL):
            return True
        raise AssertionError(f"Severity '{self}' has no blocking classification.")


class RuleOutcomeStatus(StrEnum):
    """Execution status for one declared Rule."""

    COMPLETED = "completed"
    NOT_EVALUATED = "not_evaluated"


class CancellationToken(Protocol):
    """Cooperative cancellation signal accepted by the public core boundary."""

    def is_cancelled(self) -> bool:
        """Return whether validation should stop cooperatively."""


class _StructuredPublicError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: Mapping[str, object] | None = None,
    ) -> None:
        super().__init__(message)
        self._code = code
        self._message = message
        # Defensive copy + MappingProxyType guarantees deep immutability across public boundaries.
        self._details = MappingProxyType(dict(details or {}))

    @property
    def code(self) -> str:
        return self._code

    @property
    def message(self) -> str:
        return self._message

    @property
    def details(self) -> Mapping[str, object]:
        return self._details


class InvalidValidationRequestError(ValueError, _StructuredPublicError):
    """The Python caller supplied invalid values to the public boundary."""


class ContractValidationError(_StructuredPublicError):
    """Validation Contract bytes were structurally or semantically invalid."""


class ArtifactGenerationError(_StructuredPublicError):
    """A completed Validation Result could not be projected into an artifact."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        artifact_kind: Literal["validation_result_json", "findings_geopackage"],
        details: Mapping[str, object] | None = None,
    ) -> None:
        if artifact_kind not in ("validation_result_json", "findings_geopackage"):
            raise ValueError("Artifact kind is unsupported.")
        super().__init__(code, message, details=details)
        self._artifact_kind = artifact_kind

    @property
    def artifact_kind(self) -> str:
        return self._artifact_kind


@dataclass(frozen=True)
class TechnicalFailureDiagnostic:
    """Safe diagnostic attached to a Technical Failure."""

    code: str
    message: str
    details: Mapping[str, object]

    def __post_init__(self) -> None:
        # object.__setattr__ bypasses FrozenInstanceError to freeze mappings in frozen dataclasses.
        object.__setattr__(self, "details", MappingProxyType(dict(self.details)))


class TechnicalFailure(Exception):
    """Validation could not complete and produced no Validation Result."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        diagnostic: TechnicalFailureDiagnostic | None = None,
    ) -> None:
        super().__init__(message)
        self._code = code
        self._message = message
        self._diagnostic = diagnostic

    @property
    def code(self) -> str:
        return self._code

    @property
    def message(self) -> str:
        return self._message

    @property
    def diagnostic(self) -> TechnicalFailureDiagnostic | None:
        return self._diagnostic


@dataclass(frozen=True)
class ResourceBudget:
    """Finite per-call validation resource limits."""

    max_source_bytes: int
    max_archive_entries: int
    max_expanded_archive_bytes: int
    max_layers: int
    max_fields_per_layer: int
    max_features_per_layer: int
    max_total_features: int
    max_coordinates_per_feature: int
    max_total_coordinates: int
    max_variable_width_value_bytes: int
    max_total_variable_width_bytes: int
    max_findings: int
    max_spatial_candidate_pairs_per_rule: int
    max_total_spatial_candidate_pairs: int

    def __post_init__(self) -> None:
        for limit in fields(self):
            value = getattr(self, limit.name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise InvalidValidationRequestError(
                    "invalid_resource_budget",
                    "Resource Budget values must be positive finite integers.",
                    details={"field": limit.name, "value": value},
                )

    @classmethod
    def phase01_local_v1(cls) -> ResourceBudget:
        """Return the immutable built-in Phase 01 local execution budget."""

        return cls(
            max_source_bytes=157_286_400,
            max_archive_entries=256,
            max_expanded_archive_bytes=629_145_600,
            max_layers=32,
            max_fields_per_layer=128,
            max_features_per_layer=500_000,
            max_total_features=1_000_000,
            max_coordinates_per_feature=250_000,
            max_total_coordinates=10_000_000,
            max_variable_width_value_bytes=1_048_576,
            max_total_variable_width_bytes=268_435_456,
            max_findings=100_000,
            max_spatial_candidate_pairs_per_rule=2_000_000,
            max_total_spatial_candidate_pairs=5_000_000,
        )


@dataclass(frozen=True)
class ExecutionControl:
    """Finite cooperative execution controls for one validation call."""

    max_elapsed_seconds: float
    cancellation_token: CancellationToken | None = None

    def __post_init__(self) -> None:
        if (
            isinstance(self.max_elapsed_seconds, bool)
            or not isinstance(self.max_elapsed_seconds, int | float)
            or not isfinite(self.max_elapsed_seconds)
            or self.max_elapsed_seconds <= 0
        ):
            raise InvalidValidationRequestError(
                "invalid_execution_control",
                "Execution Control max_elapsed_seconds must be a positive finite number.",
                details={"field": "max_elapsed_seconds", "value": self.max_elapsed_seconds},
            )
        if self.cancellation_token is not None and not callable(
            getattr(self.cancellation_token, "is_cancelled", None)
        ):
            raise InvalidValidationRequestError(
                "invalid_execution_control",
                "Execution Control cancellation_token must expose is_cancelled().",
                details={"field": "cancellation_token"},
            )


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


@dataclass(frozen=True, eq=False)
class ValidationContract:
    """A checked Validation Contract with its Rule plan, made by load_validation_contract."""

    _contract: _ValidationContract = field(repr=False)
    _plan: _RulePlan = field(repr=False)

    @property
    def rule_types(self) -> Mapping[str, str]:
        """Map each declared Rule identifier to its Rule Type, in declaration order."""

        return MappingProxyType(
            {rule.header.rule_id: rule.rule_type.name for rule in self._contract.rules}
        )


def load_validation_contract(validation_contract_bytes: bytes) -> ValidationContract:
    """Load and check Validation Contract bytes, or raise ContractValidationError."""

    _validate_request_bytes(
        validation_contract_bytes,
        field_name="validation_contract_bytes",
        code="invalid_validation_contract_bytes",
    )
    try:
        return _check_contract(validation_contract_bytes, before_planning=lambda: None)
    except ContractValidationError:
        raise
    except Exception as error:
        raise _unexpected_failure(error) from error


def _check_contract(
    validation_contract_bytes: bytes, *, before_planning: Callable[[], None]
) -> ValidationContract:
    from geolint_core._contracts import load_validation_contract as load
    from geolint_core._rule_plan import compile_rule_plan

    contract = load(validation_contract_bytes)
    before_planning()
    return ValidationContract(contract, compile_rule_plan(contract))


def validate_delivery_package(
    delivery_package_bytes: bytes,
    validation_contract_bytes: bytes,
    *,
    resource_budget: ResourceBudget,
    execution_control: ExecutionControl,
) -> ValidationResult:
    """Validate immutable Delivery Package bytes against Validation Contract bytes."""

    _validate_request_bytes(
        delivery_package_bytes,
        field_name="delivery_package_bytes",
        code="invalid_delivery_package_bytes",
    )
    _validate_request_bytes(
        validation_contract_bytes,
        field_name="validation_contract_bytes",
        code="invalid_validation_contract_bytes",
    )
    if not isinstance(resource_budget, ResourceBudget):
        raise InvalidValidationRequestError(
            "invalid_resource_budget",
            "resource_budget must be a ResourceBudget instance.",
            details={"field": "resource_budget"},
        )
    if not isinstance(execution_control, ExecutionControl):
        raise InvalidValidationRequestError(
            "invalid_execution_control",
            "execution_control must be an ExecutionControl instance.",
            details={"field": "execution_control"},
        )

    try:
        # Lazy imports keep the public entrypoint lightweight and isolate C-extension modules.
        from geolint_core._execution import _ExecutionGuard
        from geolint_core._ingestion import ingest_delivery_package
        from geolint_core._provenance import build_result_provenance
        from geolint_core._validation import evaluate_rule_plan
        from geolint_core._validation_result import assemble_validation_result

        guard = _ExecutionGuard(execution_control)
        guard.check()
        # A deadline or cancellation observed after parsing still wins over planning diagnostics.
        validation_contract = _check_contract(
            validation_contract_bytes, before_planning=guard.check
        )
        contract, plan = validation_contract._contract, validation_contract._plan
        guard.check()
        package_snapshot = ingest_delivery_package(
            delivery_package_bytes, resource_budget, guard=guard
        )
        guard.check()

        evaluation = evaluate_rule_plan(
            plan, contract, package_snapshot, resource_budget=resource_budget, guard=guard
        )
        provenance = build_result_provenance(
            contract,
            delivery_package_bytes=delivery_package_bytes,
            delivery_package_format=package_snapshot.format,
            validation_contract_bytes=validation_contract_bytes,
        )
        result = assemble_validation_result(plan, evaluation, provenance)
        guard.check()
        return result
    except ContractValidationError, TechnicalFailure:
        raise
    except Exception as error:
        raise _unexpected_failure(error) from error


def _unexpected_failure(error: Exception) -> TechnicalFailure:
    if isinstance(error, MemoryError):
        code = "engine_resource_exhausted"
        message = "Validation engine resources were exhausted."
    else:
        code = "engine_internal_error"
        message = "Validation engine could not complete."
    return TechnicalFailure(code, message, diagnostic=TechnicalFailureDiagnostic(code, message, {}))


def _validate_request_bytes(value: bytes, *, field_name: str, code: str) -> None:
    if not isinstance(value, bytes) or len(value) == 0:
        raise InvalidValidationRequestError(
            code,
            f"{field_name} must be non-empty immutable bytes.",
            details={"field": field_name},
        )


def serialize_validation_result_json(result: ValidationResult) -> bytes:
    """Serialize a completed Validation Result as canonical UTF-8 JSON bytes."""

    from geolint_core._canonical_json import serialize_validation_result_json as serialize

    return serialize(result)


def write_findings_geopackage(
    result: ValidationResult, destination: str | Path, *, replace: bool = False
) -> None:
    """Atomically publish a GeoPackage projection of a completed Validation Result."""

    from geolint_core._findings_geopackage import write_findings_geopackage as write

    if not isinstance(destination, str | Path):
        raise ArtifactGenerationError(
            "invalid_artifact_request",
            "The GeoPackage destination is invalid.",
            artifact_kind="findings_geopackage",
        )
    write(result, Path(destination), replace=replace)


__all__ = [
    "ArtifactGenerationError",
    "CancellationToken",
    "ContractValidationError",
    "ExecutionControl",
    "Finding",
    "InvalidValidationRequestError",
    "ResourceBudget",
    "ResultProvenance",
    "RuleOutcome",
    "RuleOutcomeStatus",
    "Severity",
    "TechnicalFailure",
    "TechnicalFailureDiagnostic",
    "ValidationContract",
    "ValidationResult",
    "Verdict",
    "__version__",
    "load_validation_contract",
    "serialize_validation_result_json",
    "validate_delivery_package",
    "write_findings_geopackage",
]
