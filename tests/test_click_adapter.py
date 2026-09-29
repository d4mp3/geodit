from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner as ClickRunner
from typer.testing import CliRunner as TyperRunner

from geolint_cli.main import app, click_cli

_CORPUS = Path(__file__).parent / "corpus" / "json_v1"


@pytest.mark.parametrize("command", ["validate", "v"])
def test_click_matches_existing_completed_result_and_streams(command: str) -> None:
    args = [command, str(_CORPUS / "point.gpkg"), "-c", str(_CORPUS / "pass.yml")]

    old = TyperRunner().invoke(app, args)
    new = ClickRunner().invoke(click_cli, args)

    assert new.exit_code == old.exit_code == 0
    assert new.stdout_bytes == old.stdout_bytes
    assert new.stderr_bytes == old.stderr_bytes == b""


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

    old = TyperRunner().invoke(app, args, input=source)
    new = ClickRunner().invoke(click_cli, args, input=source)

    assert new.exit_code == old.exit_code == 0
    assert new.stdout_bytes == old.stdout_bytes
    assert new.stderr_bytes == old.stderr_bytes == b""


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
    result = ClickRunner().invoke(click_cli, args)

    assert result.exit_code == 64
    assert result.stdout_bytes == b""
    assert result.stderr_bytes


def test_click_keeps_configuration_failure_before_missing_paths(tmp_path: Path) -> None:
    result = ClickRunner().invoke(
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
