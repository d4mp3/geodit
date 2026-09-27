from __future__ import annotations

from typer.testing import CliRunner

import geolint_core
from geolint_cli.main import cli


def test_core_package_exposes_version() -> None:
    assert geolint_core.__version__ == "0.1.0"


def test_cli_help_lists_validate_command_and_short_alias() -> None:
    result = CliRunner().invoke(cli, ["--help"])

    assert result.exit_code == 0
    assert "validate" in result.output
    assert "v" in result.output


def test_cli_validate_help_uses_subcommand_contract() -> None:
    result = CliRunner().invoke(cli, ["validate", "--help"])

    assert result.exit_code == 0
    assert "Usage:" in result.output
    assert "validate" in result.output
    assert "DELIVERY_PACKAGE" in result.output
    assert "-c" in result.output
    assert "--contract" in result.output
