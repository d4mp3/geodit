from __future__ import annotations

import json
import re
from collections.abc import Mapping
from math import isfinite
from pathlib import Path
from typing import TYPE_CHECKING, assert_never

import click

from geodit_cli import _streams
from geodit_core import (
    DatasetTarget,
    FeatureTarget,
    FieldTarget,
    FindingTarget,
    LayerTarget,
    PublicationPlan,
    ValidationResult,
    Verdict,
)

if TYPE_CHECKING:
    from geodit_cli._outcomes import Diagnostic

_PREVIEW_LIMIT = 10
_TEXT_LIMIT = 240
_CODE = re.compile(r"[a-z][a-z0-9_]{0,79}\Z")
_DEPTH_LIMIT = 3


def _bounded(value: object) -> str:
    text = str(value).replace("\r", " ").replace("\n", " ")
    text = "".join(character if character.isprintable() else " " for character in text)
    return text[:_TEXT_LIMIT] + ("…" if len(text) > _TEXT_LIMIT else "")


def _safe_code(value: str) -> str:
    return value if _CODE.fullmatch(value) else "unknown_failure"


def _bounded_value(value: object, depth: int = 0) -> object:
    if isinstance(value, str):
        return _bounded(value)
    if value is None or isinstance(value, bool | int):
        return value
    if isinstance(value, float):
        return value if isfinite(value) else None
    if depth >= _DEPTH_LIMIT:
        return None
    if isinstance(value, Mapping):
        return {
            _bounded(key): _bounded_value(item, depth + 1)
            for key, item in value.items()
            if isinstance(key, str)
        }
    if isinstance(value, tuple | list):
        return [_bounded_value(item, depth + 1) for item in value]
    return None


def _text_fact(value: object) -> str:
    return value if isinstance(value, str) else json.dumps(value)


def emit_error(error_format: str, diagnostic: Diagnostic) -> None:
    # The core states its diagnostics display-safe, so they are only bounded, never redacted.
    message = _bounded(diagnostic.message)
    safe_details = {
        _bounded(key): _bounded_value(value) for key, value in diagnostic.details.items()
    }
    if error_format == "json":
        document: dict[str, object] = {
            "cli_error_schema_version": 2,
            "exit_code": int(diagnostic.exit_code),
            "kind": diagnostic.kind,
        }
        if diagnostic.category is not None:
            document["category"] = diagnostic.category.value
        document |= {
            "code": _safe_code(diagnostic.code),
            "message": message,
            "suggested_action": diagnostic.suggested_action,
            "details": safe_details,
        }
        click.echo(
            json.dumps(
                document,
                ensure_ascii=True,
                separators=(",", ":"),
            ),
            err=True,
        )
    else:
        suffix = ""
        if "verdict" in safe_details:
            suffix = f" Completed Verdict: {str(safe_details['verdict']).upper()}."
        elif diagnostic.category is not None and safe_details:
            facts = ", ".join(f"{key}={_text_fact(value)}" for key, value in safe_details.items())
            suffix = f" [{facts}]"
        click.echo(message + suffix, err=True)


def show_start(status: str) -> None:
    if status == "always" or (status == "auto" and _streams.stderr_is_terminal()):
        click.echo("Validating Dataset Artifact…", err=True)


def _target(target: FindingTarget) -> str:
    match target:
        case DatasetTarget():
            return "kind=dataset"
        case LayerTarget(layer=layer):
            return f"kind=layer, layer={_bounded(layer)}"
        case FieldTarget(layer=layer, field=field):
            return f"kind=field, layer={_bounded(layer)}, field={_bounded(field)}"
        case FeatureTarget(layer=layer, index=index):
            return f"kind=feature, layer={_bounded(layer)}, feature_ref={{'index': {index}}}"
        case _:
            assert_never(target)


def show_result(status: str, result: ValidationResult, publication: PublicationPlan) -> None:
    if status == "never" or (status == "auto" and not _streams.stderr_is_terminal()):
        return
    summary = result.summary
    provenance = result.provenance
    click.echo(f"Verdict: {result.verdict.value.upper()}", err=True)
    click.echo(
        "Findings: "
        f"{summary.findings_total} total, {summary.findings_blocking} blocking, "
        f"{summary.findings_total - summary.findings_blocking} non-blocking "
        f"(critical {summary.findings_critical}, error {summary.findings_error}, "
        f"warning {summary.findings_warning}, info {summary.findings_info})",
        err=True,
    )
    click.echo(
        "Validation Contract: "
        f"{_bounded(provenance.validation_contract_id)}@"
        f"{_bounded(provenance.validation_contract_version)}",
        err=True,
    )
    destination = publication.json_destination
    # The CLI plans a stream destination only for stdout.
    json_path = destination if isinstance(destination, Path) else None
    click.echo(
        f"Canonical JSON: {_bounded('stdout' if json_path is None else json_path)}", err=True
    )
    if publication.findings_destination is not None:
        click.echo(f"Findings GeoPackage: {_bounded(publication.findings_destination)}", err=True)
    preview = (
        [finding for finding in result.findings if finding.severity.is_blocking]
        if result.verdict is Verdict.FAIL
        else result.findings
    )
    for finding in preview[:_PREVIEW_LIMIT]:
        click.echo(
            f"{_bounded(finding.finding_id)} [{finding.severity.value}] "
            f"{_bounded(finding.rule_id)} ({_target(finding.target)}): {_bounded(finding.message)} "
            f"Action: {_bounded(finding.suggested_action)}",
            err=True,
        )
    if len(preview) > _PREVIEW_LIMIT:
        click.echo(f"Preview truncated: {len(preview) - _PREVIEW_LIMIT} more Findings.", err=True)
    click.echo(
        "Complete Findings: "
        + ("canonical JSON on stdout" if json_path is None else f"{_bounded(json_path)}"),
        err=True,
    )
