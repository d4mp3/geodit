from __future__ import annotations

import dataclasses
from pathlib import Path

import click

# Core functions are looked up on the package so tests can substitute the public function.
import geodit_core
from geodit_cli import _streams
from geodit_cli._execution_profile import effective_execution_profile
from geodit_cli._inputs import capture_contract, capture_dataset_artifact, local_input_files
from geodit_cli._interrupts import cancellation_on_interrupt
from geodit_cli._outcomes import (
    UsageErrorCommand,
    UsageErrorGroup,
    exit_with,
    reported_failures,
    verdict_exit_code,
)
from geodit_cli._presentation import show_result, show_start
from geodit_core import __version__

_STDOUT = Path("-")


@click.group(name="geodit", cls=UsageErrorGroup)
@click.version_option(version=__version__)
def click_cli() -> None:
    """Geodit spatial data validation tools."""


@click.command(name="validate", cls=UsageErrorCommand)
@click.argument(
    "dataset_artifact_path", metavar="DATASET_ARTIFACT", type=click.Path(path_type=Path)
)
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
    help="Path to a complete JSON Execution Profile.",
)
@click.option(
    "--limit",
    type=str,
    multiple=True,
    metavar="FIELD=VALUE",
    help="Override one Resource Budget field. Repeatable.",
)
@click.option(
    "--max-elapsed-seconds",
    type=str,
    metavar="SECONDS",
    help="Override the cooperative deadline.",
)
@click.option(
    "--status",
    type=click.Choice(["auto", "always", "never"]),
    default="auto",
    show_default=True,
    help="Show human status on stderr: 'auto' only when stderr is a terminal.",
)
@click.option(
    "--error-format",
    type=click.Choice(["text", "json"]),
    default="text",
    show_default=True,
    help="Report runtime and configuration failures on stderr as text or JSON.",
)
def click_validate(
    dataset_artifact_path: Path,
    contract_path: Path,
    json_path: Path,
    findings_path: Path | None,
    replace: bool,
    execution_profile: Path | None,
    limit: tuple[str, ...],
    max_elapsed_seconds: str | None,
    status: str,
    error_format: str,
) -> None:
    """Validate a local Dataset Artifact.

    DATASET_ARTIFACT is the path to the local Dataset Artifact to validate, or '-' to read
    it from stdin.
    """
    with cancellation_on_interrupt() as cancellation_token, reported_failures(error_format):
        profile = effective_execution_profile(execution_profile, list(limit), max_elapsed_seconds)
        publication = geodit_core.plan_publication(
            _streams.binary_stdout() if json_path == _STDOUT else json_path,
            findings_destination=findings_path,
            replace=replace,
            inputs=local_input_files(dataset_artifact_path, contract_path, execution_profile),
        )
        if error_format == "text":
            show_start(status)
        validation_contract = capture_contract(contract_path)
        dataset_artifact_bytes = capture_dataset_artifact(
            dataset_artifact_path, profile.resource_budget
        )
        result = geodit_core.validate_dataset_artifact(
            dataset_artifact_bytes,
            validation_contract,
            resource_budget=profile.resource_budget,
            execution_control=dataclasses.replace(
                profile.execution_control, cancellation_token=cancellation_token
            ),
        )
        geodit_core.publish_validation_result(publication, result)
        show_result(status, result, publication)
        exit_with(verdict_exit_code(result.verdict))


click_cli.add_command(click_validate)
click_cli.add_command(click_validate, "v")


cli = click_cli


if __name__ == "__main__":
    cli()
