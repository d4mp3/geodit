from __future__ import annotations

import signal
from pathlib import Path
from types import FrameType
from typing import Annotated, Any

import click
import typer
from typer.core import TyperCommand, TyperGroup

from geolint_cli._validation import (
    ContractAccessFailure,
    DeliveryPackageAccessFailure,
    run_local_validation,
)
from geolint_core import ContractValidationError, TechnicalFailure, Verdict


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
) -> None:
    """Validate a local Delivery Package."""

    cancellation_token = _InterruptToken()

    def record_interrupt(_signum: int, _frame: FrameType | None) -> None:
        cancellation_token.cancelled = True

    previous_handler = signal.signal(signal.SIGINT, record_interrupt)
    try:
        try:
            result, canonical_json = run_local_validation(
                delivery_package,
                contract_path,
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
        if result.verdict is Verdict.FAIL:
            raise typer.Exit(1)
    finally:
        signal.signal(signal.SIGINT, previous_handler)


cli = app


if __name__ == "__main__":
    app()
