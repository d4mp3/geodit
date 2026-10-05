"""Contract Validation Failure diagnostics are display-safe as the core states them.

Paths name only fields the contract schema or a Rule Type declares; any other key is the
fixed placeholder. Messages are fixed texts, and the CLI renders both unchanged.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from geolint_cli.main import click_cli
from geolint_core import ContractValidationError, load_validation_contract
from support.contracts import contract, rule

_FORBIDDEN_TAG = "!!binary bGVha2Vk"
_LINES_REQUIRED = rule("lines_required", "required_layers", "{layers: [lines]}")


def _core_diagnostics(source: bytes) -> tuple[dict[str, str], ...]:
    with pytest.raises(ContractValidationError) as error:
        load_validation_contract(source)

    diagnostics = error.value.details["diagnostics"]
    assert isinstance(diagnostics, tuple)
    return tuple(dict(diagnostic) for diagnostic in diagnostics)


def _cli_diagnostics(tmp_path: Path, source: bytes) -> list[dict[str, str]]:
    contract_path = tmp_path / "contract.yml"
    contract_path.write_bytes(source)
    cli = CliRunner().invoke(
        click_cli,
        ["validate", "-", "--contract", str(contract_path), "--error-format", "json"],
        input=b"not a supported package yet",
    )

    assert cli.exit_code == 3
    reported = json.loads(cli.stderr_bytes)
    assert reported["kind"] == "contract_validation_failure"
    diagnostics: list[dict[str, str]] = reported["details"]["diagnostics"]
    return diagnostics


def _paths(diagnostics: tuple[dict[str, str], ...] | list[dict[str, str]]) -> list[str]:
    return [diagnostic["path"] for diagnostic in diagnostics]


def test_misspelled_line_layer_is_reported_at_the_declared_field_by_core_and_cli(
    tmp_path: Path,
) -> None:
    source = contract(
        rule(
            "endpoints_near_points",
            "endpoint_near_feature",
            "{line_layr: lines, target_layer: points, max_distance_m: 5}",
        )
    )

    core = _core_diagnostics(source)

    assert core == (
        {
            "code": "unknown_field",
            "path": "$.rules[0].config.<field>",
            "message": "endpoint_near_feature config contains an unknown field.",
        },
        {
            "code": "invalid_layer_name",
            "path": "$.rules[0].config.line_layer",
            "message": "Rule layer must be non-empty text.",
        },
        {
            "code": "missing_required_field",
            "path": "$.rules[0].config.line_layer",
            "message": "endpoint_near_feature config is missing line_layer.",
        },
    )
    assert _cli_diagnostics(tmp_path, source) == list(core)


@pytest.mark.parametrize(
    ("source", "path"),
    [
        pytest.param(
            contract(
                rule(
                    "endpoints_near_points",
                    "endpoint_near_feature",
                    "{line_layer: lines, target_layer: points, max_distance_m: -1}",
                )
            ),
            "$.rules[0].config.max_distance_m",
            id="max_distance_m",
        ),
        pytest.param(
            contract(
                rule(
                    "unique_line_ids",
                    "unique_values",
                    "{layer: lines, field: line_id, null_policy: sometimes}",
                )
            ),
            "$.rules[0].config.null_policy",
            id="null_policy",
        ),
        pytest.param(
            contract(_LINES_REQUIRED, boundary="{bbox: [0, 0, -1, 1]}"),
            "$.boundary.bbox",
            id="bbox",
        ),
    ],
)
def test_cli_paths_name_every_declared_field(tmp_path: Path, source: bytes, path: str) -> None:
    core = _core_diagnostics(source)

    assert _paths(core) == [path]
    assert _cli_diagnostics(tmp_path, source) == list(core)


# Every undeclared key below is `leaked`, so its text must never reach a path.
@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(
            contract(_LINES_REQUIRED) + b"leaked: value\n",
            [("unknown_field", "$.<field>")],
            id="unknown-root-field",
        ),
        pytest.param(
            contract(_LINES_REQUIRED) + b"leaked: {leaked: 1, leaked: 2}\n",
            [("unknown_field", "$.<field>"), ("duplicate_key", "$.<field>.<field>")],
            id="key-nested-under-an-unknown-field",
        ),
        pytest.param(
            contract(_LINES_REQUIRED) + f"leaked: [{{leaked: {_FORBIDDEN_TAG}}}]\n".encode(),
            [("forbidden_yaml_tag", "$.<field>[0].<field>")],
            id="key-nested-under-an-unknown-field-in-a-rejected-document",
        ),
        pytest.param(
            contract(_LINES_REQUIRED, contract_id="{leaked: 1, leaked: 2}"),
            [("invalid_contract_id", "$.contract_id"), ("duplicate_key", "$.contract_id.<field>")],
            id="key-under-a-declared-text-field",
        ),
        pytest.param(
            contract(rule("lines_required", "required_layers", "{layers: [lines], leaked: 1}")),
            [("unknown_field", "$.rules[0].config.<field>")],
            id="unknown-config-field",
        ),
        pytest.param(
            contract(
                rule(
                    "endpoints_near_points",
                    "endpoint_near_feature",
                    f"{{line_layer: {_FORBIDDEN_TAG}, target_layer: points, max_distance_m: 5}}",
                )
            ),
            [("forbidden_yaml_tag", "$.rules[0].config.line_layer")],
            id="declared-config-field-in-a-rejected-document",
        ),
        pytest.param(
            contract(
                rule(
                    "lines_required",
                    "required_layers",
                    f"{{layers: [lines], line_layer: {_FORBIDDEN_TAG}}}",
                )
            ),
            [("forbidden_yaml_tag", "$.rules[0].config.<field>")],
            id="config-field-of-another-rule-type-in-a-rejected-document",
        ),
        pytest.param(
            contract(rule("lines_required", "leaked", f"{{layers: [{_FORBIDDEN_TAG}]}}")),
            [("forbidden_yaml_tag", "$.rules[0].config.<field>[0]")],
            id="config-field-of-an-unknown-rule-type",
        ),
        pytest.param(
            contract(_LINES_REQUIRED, boundary=f"{{bbox: [{_FORBIDDEN_TAG}, 0, 1, 1]}}"),
            [("forbidden_yaml_tag", "$.boundary.bbox[0]")],
            id="boundary-part",
        ),
        pytest.param(
            contract(_LINES_REQUIRED, boundary=f"{{bbox: {{leaked: {_FORBIDDEN_TAG}}}}}"),
            [("forbidden_yaml_tag", "$.boundary.bbox.<field>")],
            id="key-under-a-boundary-part",
        ),
    ],
)
def test_undeclared_keys_appear_in_paths_only_as_the_placeholder(
    tmp_path: Path, source: bytes, expected: list[tuple[str, str]]
) -> None:
    core = _core_diagnostics(source)

    assert [(diagnostic["code"], diagnostic["path"]) for diagnostic in core] == expected
    assert _cli_diagnostics(tmp_path, source) == list(core)


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(b"rules: [leaked\n", id="malformed-yaml-while-scanning"),
        pytest.param(contract(_LINES_REQUIRED) + b"  - *leaked\n", id="undefined-alias"),
        pytest.param(
            contract(rule("leaked_required", "required_columns", "{layer: leaked, columns: [x]}")),
            id="missing-prerequisite-provider",
        ),
        pytest.param(
            contract(
                rule("leaked_a", "required_layers", "{layers: [leaked]}"),
                rule("leaked_b", "required_layers", "{layers: [leaked]}"),
            ),
            id="duplicate-prerequisite-provider",
        ),
        pytest.param(
            contract(
                rule("leaked_present", "required_layers", "{layers: [leaked]}", severity="info"),
                rule("leaked_has_x", "required_columns", "{layer: leaked, columns: [x]}"),
            ),
            id="non-blocking-prerequisite-provider",
        ),
    ],
)
def test_no_message_interpolates_contract_or_parser_text(tmp_path: Path, source: bytes) -> None:
    core = _core_diagnostics(source)

    assert core
    assert not [diagnostic for diagnostic in core if "leaked" in diagnostic["message"]]
    assert _cli_diagnostics(tmp_path, source) == list(core)


def test_malformed_yaml_is_reported_with_one_fixed_message() -> None:
    assert (
        _core_diagnostics(b"rules: [unclosed\n")
        == (
            {
                "code": "malformed_yaml",
                "path": "$",
                "message": "Validation Contract YAML is malformed.",
            },
        )
        * 2
    )
