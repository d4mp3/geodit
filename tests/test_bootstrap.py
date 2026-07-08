from __future__ import annotations

from typer.testing import CliRunner

import geolint_core
from geolint_cli.main import cli


def test_core_package_exposes_version() -> None:
    assert geolint_core.__version__ == "0.1.0"


def test_cli_help_lists_run_command() -> None:
    result = CliRunner().invoke(cli, ["--help"])

    assert result.exit_code == 0
    assert "run" in result.output


def test_cli_run_help_uses_subcommand_contract() -> None:
    result = CliRunner().invoke(cli, ["run", "--help"])

    assert result.exit_code == 0
    assert "Usage:" in result.output
    assert "run" in result.output
    assert "INPUT_PATH" in result.output
