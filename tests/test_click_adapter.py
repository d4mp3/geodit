from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner

from geolint_cli.main import click_cli

_CORPUS = Path(__file__).parent / "corpus" / "json_v1"


@pytest.mark.parametrize("command", ["validate", "v"])
def test_click_emits_canonical_result_and_separate_streams(command: str) -> None:
    args = [command, str(_CORPUS / "point.gpkg"), "-c", str(_CORPUS / "pass.yml")]

    result = CliRunner().invoke(click_cli, args)

    assert result.exit_code == 0
    assert result.stdout_bytes == (_CORPUS / "pass.json").read_bytes()
    assert result.stderr_bytes == b""


def test_click_accepts_stdin_and_repeatable_limits() -> None:
    args = [
        "validate",
        "-",
        "-c",
        str(_CORPUS / "pass.yml"),
        "--limit",
        "max_layers=32",
        "--limit",
        "max_source_bytes=1000000",
    ]
    source = (_CORPUS / "point.gpkg").read_bytes()

    path_args = [*args]
    path_args[1] = str(_CORPUS / "point.gpkg")
    path_result = CliRunner().invoke(click_cli, path_args)
    stdin_result = CliRunner().invoke(click_cli, args, input=source)

    assert stdin_result.exit_code == path_result.exit_code == 0
    assert stdin_result.stdout_bytes == path_result.stdout_bytes
    assert stdin_result.stderr_bytes == path_result.stderr_bytes == b""


@pytest.mark.parametrize(
    "args",
    [
        ["unknown"],
        ["--unknown"],
        ["validate", "--unknown"],
        ["validate"],
        ["validate", "delivery.gpkg"],
    ],
)
def test_click_parser_errors_exit_64(args: list[str]) -> None:
    result = CliRunner().invoke(click_cli, args)

    assert result.exit_code == 64
    assert result.stdout_bytes == b""
    assert result.stderr_bytes


def test_click_keeps_configuration_failure_before_missing_paths(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        click_cli,
        [
            "validate",
            str(tmp_path / "missing.gpkg"),
            "-c",
            str(tmp_path / "missing.yml"),
            "--limit",
            "max_layers=0",
        ],
    )

    assert result.exit_code == 64
    assert result.stdout_bytes == b""
    assert result.stderr_bytes == b"Resource Budget override is invalid.\n"
