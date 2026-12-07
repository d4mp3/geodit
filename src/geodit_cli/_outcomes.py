from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, NoReturn

import click

from geodit_cli._execution_profile import ExecutionProfileError
from geodit_cli._inputs import ContractAccessFailure, DatasetArtifactAccessFailure
from geodit_cli._presentation import emit_error
from geodit_core import (
    ArtifactGenerationError,
    ContractValidationError,
    TechnicalFailure,
    TechnicalFailureCategory,
    Verdict,
)


class ExitCode(IntEnum):
    PASS = 0
    FAIL = 1
    TECHNICAL_FAILURE = 2
    CONTRACT_FAILURE = 3
    UNSUPPORTED_FORMAT = 4
    ARTIFACT_FAILURE = 5
    USAGE_ERROR = 64
    INTERRUPTED = 130


@dataclass(frozen=True)
class Diagnostic:
    exit_code: ExitCode
    kind: str
    code: str
    message: str
    suggested_action: str
    details: Mapping[str, object] = field(default_factory=dict)
    category: TechnicalFailureCategory | None = None


_PUBLICATION_ACTIONS = {
    "validation_result_json": "Choose a writable JSON destination.",
    "findings_geopackage": "Choose a writable Findings GeoPackage destination.",
}


def verdict_exit_code(verdict: Verdict) -> ExitCode:
    return ExitCode.FAIL if verdict is Verdict.FAIL else ExitCode.PASS


def exit_with(exit_code: ExitCode) -> NoReturn:
    # Click passes the code through unchanged, so callers would otherwise see the enum member.
    raise click.exceptions.Exit(int(exit_code))


def _technical_failure(category: TechnicalFailureCategory) -> tuple[ExitCode, str, str]:
    inspect_input = "Inspect the Dataset Artifact and execution limits."
    match category:
        case (
            TechnicalFailureCategory.UNREADABLE_INPUT
            | TechnicalFailureCategory.LIMIT_EXCEEDED
            | TechnicalFailureCategory.ENGINE_FAILURE
        ):
            return ExitCode.TECHNICAL_FAILURE, "technical_failure", inspect_input
        case TechnicalFailureCategory.UNSUPPORTED_FORMAT:
            return (
                ExitCode.UNSUPPORTED_FORMAT,
                "technical_failure",
                "Provide one GeoPackage or a ZIP archive containing Shapefiles.",
            )
        case TechnicalFailureCategory.CANCELLED:
            return ExitCode.INTERRUPTED, "interrupted", inspect_input


def classify_failure(error: Exception) -> Diagnostic:
    match error:
        case ExecutionProfileError():
            return Diagnostic(
                ExitCode.USAGE_ERROR,
                "cli_configuration_error",
                "invalid_execution_profile",
                str(error),
                "Correct the Execution Profile or overrides.",
            )
        case ContractAccessFailure():
            return Diagnostic(
                ExitCode.CONTRACT_FAILURE,
                "contract_access_failure",
                "contract_access_failed",
                str(error),
                "Provide a readable Validation Contract.",
            )
        case ContractValidationError():
            return Diagnostic(
                ExitCode.CONTRACT_FAILURE,
                "contract_validation_failure",
                error.code,
                error.message,
                "Correct the Validation Contract.",
                error.details,
            )
        case DatasetArtifactAccessFailure():
            return Diagnostic(
                ExitCode.TECHNICAL_FAILURE,
                "dataset_artifact_access_failure",
                "dataset_artifact_access_failed",
                str(error),
                "Provide a readable Dataset Artifact.",
            )
        case TechnicalFailure():
            exit_code, kind, suggested_action = _technical_failure(error.category)
            return Diagnostic(
                exit_code,
                kind,
                error.code,
                error.message,
                suggested_action,
                error.details,
                error.category,
            )
        case ArtifactGenerationError():
            # Publishing a valid request always states its commit state, so a failure without
            # one comes from planning, before validation.
            return Diagnostic(
                ExitCode.ARTIFACT_FAILURE,
                "artifact_generation_failure",
                error.code,
                error.message,
                "Choose a safe output destination."
                if error.commit_state is None
                else _PUBLICATION_ACTIONS[error.artifact_kind],
                error.details,
            )
        case _:
            return Diagnostic(
                ExitCode.TECHNICAL_FAILURE,
                "cli_internal_error",
                "cli_internal_error",
                "The CLI could not complete validation.",
                "Retry the command or report the failure.",
            )


@contextmanager
def reported_failures(error_format: str) -> Iterator[None]:
    try:
        yield
    except click.exceptions.Exit:
        raise
    except Exception as error:
        diagnostic = classify_failure(error)
        emit_error(error_format, diagnostic)
        exit_with(diagnostic.exit_code)


class UsageErrorCommand(click.Command):
    def make_context(
        self,
        info_name: str | None,
        args: list[str],
        parent: click.Context | None = None,
        **extra: Any,
    ) -> click.Context:
        try:
            return super().make_context(info_name, args, parent=parent, **extra)
        except click.UsageError as error:
            # Click types exit_code as a class constant but exits with the value read from
            # the raised instance, so this instance exits with the usage error code.
            error.exit_code = int(ExitCode.USAGE_ERROR)  # type: ignore[misc]
            raise


class UsageErrorGroup(UsageErrorCommand, click.Group):
    def resolve_command(
        self, ctx: click.Context, args: list[str]
    ) -> tuple[str | None, click.Command | None, list[str]]:
        try:
            return super().resolve_command(ctx, args)
        except click.UsageError as error:
            # Click types exit_code as a class constant but exits with the value read from
            # the raised instance, so this instance exits with the usage error code.
            error.exit_code = int(ExitCode.USAGE_ERROR)  # type: ignore[misc]
            raise
