from __future__ import annotations

import signal
from pathlib import Path
from types import FrameType
from typing import Annotated, Any

import click
import typer
from typer.core import TyperCommand, TyperGroup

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
    write_findings_geopackage,
)


class _InterruptToken:
    cancelled = False

    def is_cancelled(self) -> bool:
        return self.cancelled


class _UsageErrorExitCodeMixin(click.Command):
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


class _UsageErrorCommand(_UsageErrorExitCodeMixin, TyperCommand):
    pass


class _UsageErrorGroup(_UsageErrorExitCodeMixin, TyperGroup):
    pass


app = typer.Typer(
    cls=_UsageErrorGroup,
    help="GeoLint spatial data validation tools.",
)


@app.callback()
def main() -> None:
    """GeoLint spatial data validation tools."""


@app.command("v", cls=_UsageErrorCommand)
@app.command("validate", cls=_UsageErrorCommand)
def validate(
    delivery_package: Annotated[
        Path,
        typer.Argument(
            help="Path to the local Delivery Package to validate.",
        ),
    ],
    contract_path: Annotated[
        Path,
        typer.Option(
            "--contract",
            "-c",
            help="Path to the Validation Contract YAML.",
        ),
    ],
    findings_path: Annotated[
        Path | None,
        typer.Option("--findings", help="Write the Findings GeoPackage to this path."),
    ] = None,
    replace: Annotated[
        bool,
        typer.Option("--replace", help="Replace an existing Findings GeoPackage."),
    ] = False,
    execution_profile: Annotated[
        Path | None,
        typer.Option("--execution-profile", help="Complete JSON Execution Profile."),
    ] = None,
    limit: Annotated[
        list[str] | None,
        typer.Option("--limit", help="Override one Resource Budget field."),
    ] = None,
    max_elapsed_seconds: Annotated[
        str | None,
        typer.Option("--max-elapsed-seconds", help="Override the cooperative deadline."),
    ] = None,
) -> None:
    """Validate a local Delivery Package."""

    cancellation_token = _InterruptToken()

    def record_interrupt(_signum: int, _frame: FrameType | None) -> None:
        cancellation_token.cancelled = True

    previous_handler = signal.signal(signal.SIGINT, record_interrupt)
    try:
        try:
            resource_budget, execution_control = effective_execution_profile(
                execution_profile, limit or [], max_elapsed_seconds
            )
        except ExecutionProfileError as error:
            typer.echo(str(error), err=True)
            raise typer.Exit(64) from error
        if findings_path is not None and (
            findings_path.is_dir()
            or findings_path.is_symlink()
            or findings_path.resolve()
            in {
                path.resolve()
                for path in (delivery_package, contract_path, execution_profile)
                if path is not None
            }
            or (
                findings_path.exists()
                and any(
                    input_path.exists() and findings_path.samefile(input_path)
                    for input_path in (delivery_package, contract_path, execution_profile)
                    if input_path is not None
                )
            )
            or (findings_path.exists() and not replace)
            or not findings_path.parent.is_dir()
        ):
            typer.echo("The Findings GeoPackage destination is unsafe or already exists.", err=True)
            raise typer.Exit(5)
        try:
            result, canonical_json = run_local_validation(
                delivery_package,
                contract_path,
                resource_budget=resource_budget,
                execution_control=execution_control,
                cancellation_token=cancellation_token,
            )
        except ContractAccessFailure as error:
            typer.echo(str(error), err=True)
            raise typer.Exit(3) from error
        except DeliveryPackageAccessFailure as error:
            typer.echo(str(error), err=True)
            raise typer.Exit(2) from error
        except ContractValidationError as error:
            typer.echo(error.message, err=True)
            raise typer.Exit(3) from error
        except TechnicalFailure as error:
            typer.echo(error.message, err=True)
            raise typer.Exit(130 if error.code == "validation_cancelled" else 2) from error
        click.get_binary_stream("stdout").write(canonical_json)
        if findings_path is not None:
            try:
                write_findings_geopackage(result, findings_path, replace=replace)
            except ArtifactGenerationError as error:
                typer.echo(
                    f"{error.message} Completed Verdict: {result.verdict.value.upper()}.",
                    err=True,
                )
                raise typer.Exit(5) from error
        if result.verdict is Verdict.FAIL:
            raise typer.Exit(1)
    finally:
        signal.signal(signal.SIGINT, previous_handler)


cli = app


if __name__ == "__main__":
    app()
