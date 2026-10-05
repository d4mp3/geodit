from __future__ import annotations

import pytest
from click.testing import CliRunner

import geolint_core
from geolint_cli.main import click_cli as cli


def test_core_package_exposes_version() -> None:
    assert geolint_core.__version__ == "0.2.0"


def test_cli_help_lists_validate_command_and_short_alias() -> None:
    result = CliRunner().invoke(cli, ["--help"])

    assert result.exit_code == 0
    assert "validate" in result.output
    assert "v" in result.output
    assert "--install-completion" not in result.output
    assert "--show-completion" not in result.output


def test_cli_validate_help_uses_subcommand_contract() -> None:
    result = CliRunner().invoke(cli, ["validate", "--help"])

    assert result.exit_code == 0
    assert "Usage:" in result.output
    assert "validate" in result.output
    assert "DATASET_ARTIFACT" in result.output
    assert "Validate a local Dataset Artifact." in result.output
    assert "DATASET_ARTIFACT is the path to the local Dataset Artifact" in result.output
    assert "-c" in result.output
    assert "--contract" in result.output
    for option in (
        "--findings",
        "--replace",
        "--execution-profile",
        "--limit",
        "--max-elapsed-seconds",
    ):
        assert option in result.output


@pytest.mark.parametrize("command", ["validate", "v"])
def test_cli_aliases_have_the_same_validation_help(command: str) -> None:
    result = CliRunner().invoke(cli, [command, "--help"])

    assert result.exit_code == 0
    assert "DATASET_ARTIFACT" in result.output
    assert "--contract" in result.output


@pytest.mark.parametrize(
    "args",
    [
        ["unknown"],
        ["--unknown"],
        ["validate", "--unknown"],
        ["validate"],
        ["validate", "delivery.gpkg"],
        ["validate", "delivery.gpkg", "-c", "contract.yml", "extra"],
        ["validate", "delivery.gpkg", "-c"],
    ],
)
def test_cli_parser_errors_exit_with_usage_status(args: list[str]) -> None:
    result = CliRunner().invoke(cli, args)

    assert result.exit_code == 64
    assert result.stdout_bytes == b""
    assert result.stderr_bytes
