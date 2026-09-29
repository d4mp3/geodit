from __future__ import annotations

import signal
from pathlib import Path
from types import FrameType
from typing import Any

import click

from geolint_cli._artifacts import preflight_outputs, publish_json
from geolint_cli._execution_profile import ExecutionProfileError, effective_execution_profile
from geolint_cli._validation import (
    ContractAccessFailure,
    DeliveryPackageAccessFailure,
    run_local_validation,
)
from geolint_core import (
    ArtifactGenerationError,
    ContractValidationError,
    TechnicalFailure,
    Verdict,
    serialize_validation_result_json,
    write_findings_geopackage,
)


class _InterruptToken:
    cancelled = False

    def is_cancelled(self) -> bool:
        return self.cancelled


class _UsageErrorCommand(click.Command):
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
            error.exit_code = 64
            raise


class _UsageErrorGroup(_UsageErrorCommand, click.Group):
    def resolve_command(
        self, ctx: click.Context, args: list[str]
    ) -> tuple[str | None, click.Command | None, list[str]]:
        try:
            return super().resolve_command(ctx, args)
        except click.UsageError as error:
            error.exit_code = 64
            raise


@click.group(name="geolint", cls=_UsageErrorGroup)
def click_cli() -> None:
    """GeoLint spatial data validation tools."""


@click.command(name="validate", cls=_UsageErrorCommand)
@click.argument("delivery_package", type=click.Path(path_type=Path))
@click.option(
    "--contract",
    "-c",
    "contract_path",
    type=click.Path(path_type=Path),
    required=True,
    help="Path to the Validation Contract YAML.",
)
@click.option(
    "--json",
    "json_path",
    type=click.Path(path_type=Path),
    default=Path("-"),
    show_default=True,
    help="Write canonical JSON to this path, or '-' for stdout.",
)
@click.option(
    "--findings",
    "findings_path",
    type=click.Path(path_type=Path),
    help="Write the Findings GeoPackage to this path.",
)
@click.option("--replace", is_flag=True, help="Replace existing regular output files.")
@click.option(
    "--execution-profile",
    type=click.Path(path_type=Path),
    help="Complete JSON Execution Profile.",
)
@click.option("--limit", type=str, multiple=True, help="Override one Resource Budget field.")
@click.option("--max-elapsed-seconds", type=str, help="Override the cooperative deadline.")
def click_validate(
    delivery_package: Path,
    contract_path: Path,
    json_path: Path,
    findings_path: Path | None,
    replace: bool,
    execution_profile: Path | None,
    limit: tuple[str, ...],
    max_elapsed_seconds: str | None,
) -> None:
    """Validate a local Delivery Package.

    DELIVERY_PACKAGE is the path to the local Delivery Package to validate.
    """
    _invoke_validation(
        delivery_package,
        contract_path,
        json_path,
        findings_path,
        replace,
        execution_profile,
        list(limit),
        max_elapsed_seconds,
    )


click_cli.add_command(click_validate)
click_cli.add_command(click_validate, "v")


def _invoke_validation(
    delivery_package: Path,
    contract_path: Path,
    json_path: Path,
    findings_path: Path | None,
    replace: bool,
    execution_profile: Path | None,
    limit: list[str],
    max_elapsed_seconds: str | None,
) -> None:

    cancellation_token = _InterruptToken()

    def record_interrupt(_signum: int, _frame: FrameType | None) -> None:
        cancellation_token.cancelled = True

    previous_handler = signal.signal(signal.SIGINT, record_interrupt)
    try:
        try:
            resource_budget, execution_control = effective_execution_profile(
                execution_profile, limit, max_elapsed_seconds
            )
        except ExecutionProfileError as error:
            click.echo(str(error), err=True)
            raise click.exceptions.Exit(64) from error
        try:
            preflight_outputs(
                json_path,
                findings_path,
                replace=replace,
                delivery_package=delivery_package,
                contract_path=contract_path,
                execution_profile=execution_profile,
            )
        except ArtifactGenerationError as error:
            click.echo(error.message, err=True)
            raise click.exceptions.Exit(5) from error
        try:
            result = run_local_validation(
                delivery_package,
                contract_path,
                resource_budget=resource_budget,
                execution_control=execution_control,
                cancellation_token=cancellation_token,
            )
        except ContractAccessFailure as error:
            click.echo(str(error), err=True)
            raise click.exceptions.Exit(3) from error
        except DeliveryPackageAccessFailure as error:
            click.echo(str(error), err=True)
            raise click.exceptions.Exit(2) from error
        except ContractValidationError as error:
            click.echo(error.message, err=True)
            raise click.exceptions.Exit(3) from error
        except TechnicalFailure as error:
            click.echo(error.message, err=True)
            if error.code == "validation_cancelled":
                exit_code = 130
            elif error.code == "unsupported_package_format":
                exit_code = 4
            else:
                exit_code = 2
            raise click.exceptions.Exit(exit_code) from error
        try:
            canonical_json = serialize_validation_result_json(result)
            if json_path == Path("-"):
                stdout = click.get_binary_stream("stdout")
                stdout.write(canonical_json)
                stdout.flush()
            else:
                preflight_outputs(
                    json_path,
                    findings_path,
                    replace=replace,
                    delivery_package=delivery_package,
                    contract_path=contract_path,
                    execution_profile=execution_profile,
                )
                publish_json(canonical_json, json_path, replace=replace)
        except OSError as error:
            click.echo(
                f"The canonical JSON could not be published. "
                f"Completed Verdict: {result.verdict.value.upper()}.",
                err=True,
            )
            raise click.exceptions.Exit(5) from error
        except ArtifactGenerationError as error:
            click.echo(
                f"{error.message} Completed Verdict: {result.verdict.value.upper()}.",
                err=True,
            )
            raise click.exceptions.Exit(5) from error
        if findings_path is not None:
            try:
                preflight_outputs(
                    json_path,
                    findings_path,
                    replace=replace,
                    delivery_package=delivery_package,
                    contract_path=contract_path,
                    execution_profile=execution_profile,
                    json_committed=json_path != Path("-"),
                )
                write_findings_geopackage(result, findings_path, replace=replace)
            except ArtifactGenerationError as error:
                click.echo(
                    f"{error.message} Completed Verdict: {result.verdict.value.upper()}.",
                    err=True,
                )
                raise click.exceptions.Exit(5) from error
        if result.verdict is Verdict.FAIL:
            raise click.exceptions.Exit(1)
    finally:
        signal.signal(signal.SIGINT, previous_handler)


cli = click_cli


if __name__ == "__main__":
    cli()
