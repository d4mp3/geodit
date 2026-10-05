from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum

from geolint_core._dataset import _DatasetArtifactReadingError
from geolint_core._errors import InvalidValidationRequestError, _StructuredPublicError


class TechnicalFailureCategory(StrEnum):
    """What kind of inability to complete validation a Technical Failure reports."""

    UNREADABLE_INPUT = "unreadable_input"
    UNSUPPORTED_FORMAT = "unsupported_format"
    LIMIT_EXCEEDED = "limit_exceeded"
    CANCELLED = "cancelled"
    ENGINE_FAILURE = "engine_failure"


# Messages are fixed per code and never interpolate data, so every adapter can display
# them as stated; whatever varies between failures of one code travels in details.
_FAILURES: Mapping[str, tuple[TechnicalFailureCategory, str]] = {
    "dataset_artifact_unreadable": (
        TechnicalFailureCategory.UNREADABLE_INPUT,
        "Dataset Artifact could not be read completely.",
    ),
    "unsupported_dataset_artifact_format": (
        TechnicalFailureCategory.UNSUPPORTED_FORMAT,
        "Dataset Artifact content is not a supported format.",
    ),
    "validation_work_limit_exceeded": (
        TechnicalFailureCategory.LIMIT_EXCEEDED,
        "Validation exceeds a configured resource limit.",
    ),
    "validation_deadline_exceeded": (
        TechnicalFailureCategory.LIMIT_EXCEEDED,
        "Validation exceeded its execution deadline.",
    ),
    "validation_cancelled": (
        TechnicalFailureCategory.CANCELLED,
        "Validation was cancelled.",
    ),
    "engine_internal_error": (
        TechnicalFailureCategory.ENGINE_FAILURE,
        "Validation engine could not complete.",
    ),
    "engine_resource_exhausted": (
        TechnicalFailureCategory.ENGINE_FAILURE,
        "Validation engine resources were exhausted.",
    ),
    "validation_engine_failed": (
        TechnicalFailureCategory.ENGINE_FAILURE,
        "Validation engine could not complete an operation.",
    ),
}


class TechnicalFailure(_StructuredPublicError):
    """Validation could not complete and produced no Validation Result."""

    def __init__(self, code: str, *, details: Mapping[str, object] | None = None) -> None:
        if code not in _FAILURES:
            raise InvalidValidationRequestError(
                "invalid_technical_failure_code",
                "Technical Failure code is unknown.",
                details={"field": "code"},
            )
        category, message = _FAILURES[code]
        super().__init__(code, message, details=details)
        self._category = category

    @property
    def category(self) -> TechnicalFailureCategory:
        return self._category


def unreadable_dataset_artifact(
    error: _DatasetArtifactReadingError, artifact_format: str
) -> TechnicalFailure:
    """The Technical Failure of every reading error, raised eagerly or by a lazy value."""

    details: dict[str, object] = {"format": artifact_format}
    if error.reason is not None:
        details["reason"] = error.reason
    return TechnicalFailure("dataset_artifact_unreadable", details=details)


def unexpected_failure(error: Exception) -> TechnicalFailure:
    if isinstance(error, MemoryError):
        return TechnicalFailure("engine_resource_exhausted")
    return TechnicalFailure("engine_internal_error")


def engine_operation_failed(operation: str) -> TechnicalFailure:
    """A library the engine relies on failed during one named operation."""

    return TechnicalFailure("validation_engine_failed", details={"operation": operation})
