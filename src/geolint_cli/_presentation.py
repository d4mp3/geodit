from __future__ import annotations

import json
import re
from collections.abc import Mapping
from math import isfinite
from pathlib import Path

import click

from geolint_core import Finding, ValidationResult, Verdict

_PREVIEW_LIMIT = 10
_TEXT_LIMIT = 240
_CODE = re.compile(r"[a-z][a-z0-9_]{0,79}\Z")
_KNOWN_PATH_PARTS = frozenset(
    {
        "schema_version",
        "contract_id",
        "contract_version",
        "expected_crs",
        "boundary",
        "rules",
        "rule_id",
        "type",
        "severity",
        "suggested_action",
        "config",
        "layers",
        "layer",
        "columns",
        "field",
        "expected_type",
        "fields",
        "value",
        "tolerance",
        "target_layer",
        "target_field",
        "source_layer",
        "source_field",
        "depends_on",
        "geometry",
        "crs",
        "wkt",
        "distance",
        "min",
        "max",
    }
)
_SAFE_LIMIT_MESSAGE = re.compile(r"Delivery Package exceeds the configured [a-z -]{1,60} limit\.\Z")
_STRUCTURAL_PATH = re.compile(r"\$(?:\.[A-Za-z_][A-Za-z0-9_]*|\[[0-9]{1,5}\]){0,32}\Z")
_SENSITIVE_TEXT = re.compile(r"secret|token|password|api[_-]?key|private", re.IGNORECASE)
_KNOWN_TECHNICAL_MESSAGES = frozenset(
    {
        "Delivery Package content is not a supported format.",
        "Validation was cancelled.",
        "Validation exceeded its execution deadline.",
    }
)


def _bounded(value: object) -> str:
    text = str(value).replace("\r", " ").replace("\n", " ")
    text = "".join(character if character.isprintable() else " " for character in text)
    return text[:_TEXT_LIMIT] + ("…" if len(text) > _TEXT_LIMIT else "")


def _safe_code(value: str) -> str:
    return value if _CODE.fullmatch(value) else "unknown_failure"


def safe_core_message(kind: str, code: str, message: str) -> str:
    if kind == "technical_failure" or kind == "interrupted":
        if message in _KNOWN_TECHNICAL_MESSAGES or (
            code == "validation_work_limit_exceeded" and _SAFE_LIMIT_MESSAGE.fullmatch(message)
        ):
            return message
        return "Validation could not complete."
    if kind == "contract_validation_failure":
        return "Validation Contract is structurally or semantically invalid."
    if kind == "artifact_generation_failure":
        if code == "findings_geopackage_failed":
            return "The Findings GeoPackage could not be created."
        if code == "validation_result_json_failed":
            return "The canonical JSON could not be published."
        return "An output destination is unsafe or could not be published."
    return message


def _safe_path(value: str) -> str:
    if not _STRUCTURAL_PATH.fullmatch(value):
        return "$.<field>"
    path = re.sub(
        r"\.([A-Za-z_][A-Za-z0-9_]*)",
        lambda match: f".{match[1]}" if match[1] in _KNOWN_PATH_PARTS else ".<field>",
        value,
    )
    return _bounded(path)


def _safe_detail_text(value: str) -> str:
    if _SENSITIVE_TEXT.search(value) or any(
        character in value for character in ("/", "\\", "\n", "\r", "=")
    ):
        return "Diagnostic detail was redacted."
    return _bounded(value)


def _safe_value(value: object, depth: int = 0) -> object:
    if isinstance(value, str):
        return _safe_detail_text(value)
    if value is None or isinstance(value, bool | int):
        return value
    if isinstance(value, float):
        return value if isfinite(value) else None
    if depth >= 3:
        return None
    if isinstance(value, Mapping):
        return {
            ("redacted_detail" if _SENSITIVE_TEXT.search(key) else _safe_code(key)): (
                "Diagnostic detail was redacted."
                if _SENSITIVE_TEXT.search(key)
                else _safe_value(item, depth + 1)
            )
            for key, item in list(value.items())[:20]
            if isinstance(key, str)
        }
    if isinstance(value, tuple | list):
        return [_safe_value(item, depth + 1) for item in value[:20]]
    return None


def _safe_details(details: Mapping[str, object]) -> dict[str, object]:
    safe = {
        ("redacted_detail" if _SENSITIVE_TEXT.search(key) else _safe_code(key)): (
            "Diagnostic detail was redacted." if _SENSITIVE_TEXT.search(key) else _safe_value(value)
        )
        for key, value in list(details.items())[:20]
        if isinstance(key, str)
    }
    if len(details) > 20:
        safe["details_truncated"] = True
    diagnostics = details.get("diagnostics")
    if isinstance(diagnostics, tuple | list):
        safe["diagnostics"] = [
            {
                "code": _safe_code(item["code"]),
                "path": _safe_path(item["path"]),
                "message": (
                    "Validation Contract YAML is malformed."
                    if item["code"] == "malformed_yaml"
                    else _safe_detail_text(str(item.get("message", "Validation Contract issue.")))
                ),
            }
            for item in diagnostics
            if isinstance(item, Mapping)
            and isinstance(item.get("code"), str)
            and isinstance(item.get("path"), str)
        ]
    return safe


def emit_error(
    error_format: str,
    *,
    exit_code: int,
    kind: str,
    code: str,
    message: str,
    suggested_action: str,
    details: Mapping[str, object] | None = None,
) -> None:
    safe_details = _safe_details(details or {})
    if error_format == "json":
        click.echo(
            json.dumps(
                {
                    "cli_error_schema_version": 1,
                    "exit_code": exit_code,
                    "kind": kind,
                    "code": _safe_code(code),
                    "message": message,
                    "suggested_action": suggested_action,
                    "details": safe_details,
                },
                ensure_ascii=True,
                separators=(",", ":"),
            ),
            err=True,
        )
    else:
        suffix = ""
        if "verdict" in safe_details:
            suffix = f" Completed Verdict: {str(safe_details['verdict']).upper()}."
        click.echo(message + suffix, err=True)


def show_start(status: str) -> None:
    if status == "always" or (status == "auto" and click.get_text_stream("stderr").isatty()):
        click.echo("Validating Delivery Package…", err=True)


def _target(finding: Finding) -> str:
    return ", ".join(f"{key}={_bounded(value)}" for key, value in finding.target.items())


def show_result(
    status: str, result: ValidationResult, json_path: Path, findings_path: Path | None
) -> None:
    if status == "never" or (status == "auto" and not click.get_text_stream("stderr").isatty()):
        return
    summary = result.summary
    identity = result.provenance.details
    click.echo(f"Verdict: {result.verdict.value.upper()}", err=True)
    click.echo(
        "Findings: "
        f"{summary['findings_total']} total, {summary['findings_blocking']} blocking, "
        f"{summary['findings_total'] - summary['findings_blocking']} non-blocking "
        f"(critical {summary['findings_critical']}, error {summary['findings_error']}, "
        f"warning {summary['findings_warning']}, info {summary['findings_info']})",
        err=True,
    )
    click.echo(
        "Validation Contract: "
        f"{_bounded(identity['validation_contract_id'])}@"
        f"{_bounded(identity['validation_contract_version'])}",
        err=True,
    )
    json_destination = "stdout" if json_path == Path("-") else json_path
    click.echo(f"Canonical JSON: {_bounded(json_destination)}", err=True)
    if findings_path is not None:
        click.echo(f"Findings GeoPackage: {_bounded(findings_path)}", err=True)
    preview = (
        [finding for finding in result.findings if finding.severity.is_blocking]
        if result.verdict is Verdict.FAIL
        else result.findings
    )
    for finding in preview[:_PREVIEW_LIMIT]:
        click.echo(
            f"{_bounded(finding.finding_id)} [{finding.severity.value}] "
            f"{_bounded(finding.rule_id)} ({_target(finding)}): {_bounded(finding.message)} "
            f"Action: {_bounded(finding.suggested_action)}",
            err=True,
        )
    if len(preview) > _PREVIEW_LIMIT:
        click.echo(f"Preview truncated: {len(preview) - _PREVIEW_LIMIT} more Findings.", err=True)
    click.echo(
        "Complete Findings: "
        + ("canonical JSON on stdout" if json_path == Path("-") else f"{_bounded(json_path)}"),
        err=True,
    )
