"""Untrusted Validation Contract YAML is gated before construction, at any nesting depth."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import pytest
from click.testing import CliRunner

from geolint_cli.main import click_cli
from geolint_core import ContractValidationError, load_validation_contract
from geolint_core._untrusted_yaml import DEPTH_LIMIT
from support.contracts import contract

_DEPTH_MESSAGE = "Validation Contract exceeds the maximum container depth."


def _with_rules(rules: str) -> bytes:
    return contract().replace(b"rules: []\n", rules.encode())


# Each builder nests the `rules` value so that its deepest node sits at the given depth,
# counting the root mapping as depth 1.
def _flow_sequences(depth: int) -> bytes:
    return _with_rules("rules: " + "[" * (depth - 1) + "]" * (depth - 1) + "\n")


def _block_sequences(depth: int) -> bytes:
    return _with_rules("rules:\n" + "- " * (depth - 2) + "x\n")


def _flow_mappings(depth: int) -> bytes:
    return _with_rules("rules: " + "{a: " * (depth - 2) + "x" + "}" * (depth - 2) + "\n")


def _block_mappings(depth: int) -> bytes:
    keys = "".join("  " * level + "a:\n" for level in range(1, depth - 1))
    return _with_rules("rules:\n" + keys + "  " * (depth - 1) + "x\n")


def _diagnostic(code: str, path: str, message: str) -> dict[str, str]:
    return {"code": code, "path": path, "message": message}


_INVALID_RULE = _diagnostic(
    "invalid_rule", "$.rules[0]", "Each Rule declaration must be a mapping."
)
_MISSING_RULES = _diagnostic(
    "missing_rules", "$.rules", "Validation Contract rules must be a non-empty ordered sequence."
)
# `$.rules` sits at depth 2, so the first node beyond the limit is this many levels below it.
_LEVELS_BELOW_RULES = DEPTH_LIMIT - 1
_SEQUENCE_TOO_DEEP = (
    _diagnostic(
        "container_depth_exceeded", "$.rules" + "[0]" * _LEVELS_BELOW_RULES, _DEPTH_MESSAGE
    ),
)
# The key beside the over-deep value sits at the same depth, so it is reported too. The
# nested keys are not declared under `rules`, so each is the placeholder.
_MAPPING_TOO_DEEP = (
    _diagnostic(
        "container_depth_exceeded", "$.rules" + ".<field>" * _LEVELS_BELOW_RULES, _DEPTH_MESSAGE
    ),
    _diagnostic(
        "container_depth_exceeded",
        "$.rules" + ".<field>" * (_LEVELS_BELOW_RULES - 1) + ".<key>",
        _DEPTH_MESSAGE,
    ),
)


class _Nesting(NamedTuple):
    build: Callable[[int], bytes]
    # What the contract schema reports for the nested `rules` value.
    schema_diagnostic: dict[str, str]
    depth_diagnostics: tuple[dict[str, str], ...]
    # PyYAML scans deep flow nesting on one line much more slowly than block nesting, and
    # indentation makes block mappings grow quadratically towards the source byte limit.
    far_beyond: tuple[int, ...]


_NESTING = {
    "flow-sequences": _Nesting(_flow_sequences, _INVALID_RULE, _SEQUENCE_TOO_DEEP, (600, 1_000)),
    "block-sequences": _Nesting(
        _block_sequences, _INVALID_RULE, _SEQUENCE_TOO_DEEP, (600, 100_000)
    ),
    "flow-mappings": _Nesting(_flow_mappings, _MISSING_RULES, _MAPPING_TOO_DEEP, (600, 1_000)),
    "block-mappings": _Nesting(_block_mappings, _MISSING_RULES, _MAPPING_TOO_DEEP, (600, 900)),
}


def _failure(source: bytes) -> tuple[object, ...]:
    with pytest.raises(ContractValidationError) as error:
        load_validation_contract(source)

    diagnostics = error.value.details["diagnostics"]
    assert isinstance(diagnostics, tuple)
    return diagnostics


@pytest.mark.parametrize("style", _NESTING)
def test_nesting_at_the_depth_limit_is_not_a_depth_failure(style: str) -> None:
    nesting = _NESTING[style]

    assert _failure(nesting.build(DEPTH_LIMIT)) == (nesting.schema_diagnostic,)


@pytest.mark.parametrize(
    ("style", "depth"),
    [
        pytest.param(style, depth, id=f"{style}-{depth}")
        for style, nesting in _NESTING.items()
        for depth in (DEPTH_LIMIT + 1, *nesting.far_beyond)
    ],
)
def test_nesting_beyond_the_depth_limit_is_reported_with_the_other_contract_diagnostics(
    style: str, depth: int
) -> None:
    nesting = _NESTING[style]

    assert _failure(nesting.build(depth)) == (
        nesting.schema_diagnostic,
        *nesting.depth_diagnostics,
    )


def test_six_hundred_nested_flow_sequences_fail_contract_validation_through_the_cli(
    tmp_path: Path,
) -> None:
    contract_path = tmp_path / "contract.yml"
    # The `rules` value is 600 nested flow sequences, so its deepest node sits at depth 601.
    contract_path.write_bytes(_flow_sequences(601))

    cli = CliRunner().invoke(
        click_cli,
        ["validate", "-", "--contract", str(contract_path), "--error-format", "json"],
        input=b"not a supported package yet",
    )

    assert cli.exit_code == 3
    reported = json.loads(cli.stderr_bytes)
    assert reported["kind"] == "contract_validation_failure"
    assert "container_depth_exceeded" in {
        diagnostic["code"] for diagnostic in reported["details"]["diagnostics"]
    }
