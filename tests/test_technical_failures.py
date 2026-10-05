"""A Technical Failure states its category, one fixed message per code and structured facts."""

from __future__ import annotations

import pytest

import geolint_core
from geolint_core import InvalidValidationRequestError, TechnicalFailure

_CATEGORIES = {
    "dataset_artifact_unreadable": "unreadable_input",
    "unsupported_dataset_artifact_format": "unsupported_format",
    "validation_work_limit_exceeded": "limit_exceeded",
    "validation_deadline_exceeded": "limit_exceeded",
    "validation_cancelled": "cancelled",
    "engine_internal_error": "engine_failure",
    "engine_resource_exhausted": "engine_failure",
    "validation_engine_failed": "engine_failure",
}


@pytest.mark.parametrize(("code", "category"), _CATEGORIES.items())
def test_every_technical_failure_code_maps_to_exactly_one_category(
    code: str, category: str
) -> None:
    assert TechnicalFailure(code).category == category


@pytest.mark.parametrize("code", _CATEGORIES)
def test_every_technical_failure_code_has_one_fixed_message(code: str) -> None:
    plain = TechnicalFailure(code)
    with_facts = TechnicalFailure(code, details={"limit": "max_layers", "configured_value": 1})

    assert plain.message == with_facts.message == str(plain)
    assert plain.details == {}
    assert with_facts.details == {"limit": "max_layers", "configured_value": 1}


def test_technical_failure_messages_are_display_safe_texts() -> None:
    assert {code: TechnicalFailure(code).message for code in _CATEGORIES} == {
        "dataset_artifact_unreadable": "Dataset Artifact could not be read completely.",
        "unsupported_dataset_artifact_format": (
            "Dataset Artifact content is not a supported format."
        ),
        "validation_work_limit_exceeded": "Validation exceeds a configured resource limit.",
        "validation_deadline_exceeded": "Validation exceeded its execution deadline.",
        "validation_cancelled": "Validation was cancelled.",
        "engine_internal_error": "Validation engine could not complete.",
        "engine_resource_exhausted": "Validation engine resources were exhausted.",
        "validation_engine_failed": "Validation engine could not complete an operation.",
    }


def test_a_code_without_a_category_is_rejected() -> None:
    with pytest.raises(InvalidValidationRequestError) as error:
        TechnicalFailure("dependency_failed")

    assert error.value.code == "invalid_technical_failure_code"


def test_technical_failure_details_are_immutable() -> None:
    details = {"limit": "max_layers", "configured_value": 1}
    failure = TechnicalFailure("validation_work_limit_exceeded", details=details)
    details["limit"] = "max_findings"

    assert failure.details["limit"] == "max_layers"
    with pytest.raises(TypeError):
        failure.details["limit"] = "max_findings"  # type: ignore[index]


def test_technical_failure_has_no_separate_diagnostic() -> None:
    assert not hasattr(geolint_core, "TechnicalFailureDiagnostic")
    assert not hasattr(TechnicalFailure("validation_cancelled"), "diagnostic")
