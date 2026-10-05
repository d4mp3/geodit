"""Result schema version 1: the one projection of typed Validation Results into canonical JSON
and into the rows of Findings GeoPackage artifact schema version 1."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from typing import Final, assert_never

from geolint_core._canonical_json import canonical_json_bytes
from geolint_core._errors import ArtifactGenerationError
from geolint_core._source_type import SourceType
from geolint_core._validation_result import (
    DatasetTarget,
    FeatureTarget,
    FieldTarget,
    Finding,
    FindingTarget,
    LayerTarget,
    Point,
    ResultProvenance,
    ResultSummary,
    RuleOutcome,
    ValidationResult,
)

_RESULT_SCHEMA_VERSION: Final = 1

# The certified DDL text of the artifact's own tables; the GeoPackage writer adds the tables
# every GeoPackage carries.
FINDINGS_TABLES: Final = """CREATE TABLE validation_result (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    artifact_schema_version INTEGER NOT NULL CHECK (artifact_schema_version = 1),
    result_schema_version INTEGER NOT NULL,
    verdict TEXT NOT NULL CHECK (verdict IN ('pass', 'fail')),
    result_sha256 TEXT NOT NULL,
    delivery_package_sha256 TEXT NOT NULL,
    validation_contract_sha256 TEXT NOT NULL,
    validation_contract_id TEXT NOT NULL,
    validation_contract_version TEXT NOT NULL,
    compatibility_fingerprint TEXT NOT NULL,
    provenance_json TEXT NOT NULL
);
CREATE TABLE findings (
    fid INTEGER PRIMARY KEY,
    finding_id TEXT NOT NULL UNIQUE,
    rule_id TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('info', 'warning', 'error', 'critical')),
    message TEXT NOT NULL,
    suggested_action TEXT NOT NULL,
    target_kind TEXT NOT NULL CHECK (target_kind IN ('package', 'layer', 'field', 'feature')),
    layer_name TEXT,
    field_name TEXT,
    feature_index INTEGER,
    target_json TEXT NOT NULL,
    details_json TEXT NOT NULL,
    geom POINT
);
"""
_ARTIFACT_SCHEMA_VERSION: Final = 1


@dataclass(frozen=True)
class _FindingRow:
    """The columns of one `findings` row between its `fid` and its `geom`."""

    columns: tuple[object, ...]
    point: Point | None


@dataclass(frozen=True)
class _FindingsGeoPackageRows:
    geometry_crs: str
    result_row: tuple[object, ...]
    finding_rows: tuple[_FindingRow, ...]


class _ResultProjection:
    """One Validation Result projected once: its canonical JSON, and on request the Findings
    GeoPackage rows, which reuse the Result Provenance document and hash that exact JSON."""

    def __init__(self, result: ValidationResult) -> None:
        if not isinstance(result, ValidationResult):
            raise ArtifactGenerationError(
                "invalid_validation_result",
                "A completed Validation Result is required.",
                artifact_kind="validation_result_json",
            )
        self._result = result
        self._provenance = _provenance_document(result.provenance)
        document = {
            "result_schema_version": _RESULT_SCHEMA_VERSION,
            "verdict": result.verdict.value,
            "provenance": self._provenance,
            "rule_outcomes": [_rule_outcome_document(outcome) for outcome in result.rule_outcomes],
            "findings": [_finding_document(finding) for finding in result.findings],
            "summary": _summary_document(result.summary),
        }
        try:
            self.canonical_json = canonical_json_bytes(document)
        except (TypeError, ValueError, UnicodeError) as error:
            raise ArtifactGenerationError(
                "invalid_result_value",
                "The Validation Result cannot be serialized as JSON.",
                artifact_kind="validation_result_json",
            ) from error

    def findings_geopackage_rows(self) -> _FindingsGeoPackageRows:
        result = self._result
        provenance = result.provenance
        return _FindingsGeoPackageRows(
            geometry_crs=provenance.geometry_crs,
            result_row=(
                1,
                _ARTIFACT_SCHEMA_VERSION,
                _RESULT_SCHEMA_VERSION,
                result.verdict.value,
                f"sha256:{sha256(self.canonical_json).hexdigest()}",
                provenance.delivery_package_sha256,
                provenance.validation_contract_sha256,
                provenance.validation_contract_id,
                provenance.validation_contract_version,
                provenance.compatibility_fingerprint,
                canonical_json_bytes(self._provenance).decode("utf-8"),
            ),
            finding_rows=tuple(_finding_row(finding) for finding in result.findings),
        )


def finding_details_json(details: Mapping[str, object]) -> bytes:
    """Canonical JSON of projected Finding details, which certified Finding order compares,
    so changing how details are projected can renumber Findings."""

    return canonical_json_bytes(_details_document(details))


def _provenance_document(provenance: ResultProvenance) -> dict[str, object]:
    return {
        "delivery_package_sha256": provenance.delivery_package_sha256,
        "validation_contract_sha256": provenance.validation_contract_sha256,
        "engine_name": provenance.engine_name,
        "engine_version": provenance.engine_version,
        "engine_build_sha256": provenance.engine_build_sha256,
        "compatibility_manifest": provenance.compatibility_manifest,
        "compatibility_fingerprint": provenance.compatibility_fingerprint,
        "details": {
            "delivery_package_format": provenance.delivery_package_format,
            "validation_contract_schema_version": provenance.validation_contract_schema_version,
            "validation_contract_id": provenance.validation_contract_id,
            "validation_contract_version": provenance.validation_contract_version,
            "geometry_crs": provenance.geometry_crs,
        },
    }


def _rule_outcome_document(outcome: RuleOutcome) -> dict[str, object]:
    return {
        "rule_id": outcome.rule_id,
        "status": outcome.status.value,
        "finding_count": outcome.finding_count,
        "root_blocking_finding_ids": outcome.root_blocking_finding_ids,
    }


def _finding_document(finding: Finding) -> dict[str, object]:
    point = finding.diagnostic_geometry
    return {
        "finding_id": finding.finding_id,
        "rule_id": finding.rule_id,
        "severity": finding.severity.value,
        "message": finding.message,
        "suggested_action": finding.suggested_action,
        "target": _target_document(finding.target),
        "details": _details_document(finding.details),
        "diagnostic_geometry": (
            None if point is None else {"type": "Point", "coordinates": (point.x, point.y)}
        ),
    }


def _target_columns(target: FindingTarget) -> tuple[str, str | None, str | None, int | None]:
    """The target's kind, Layer, field and feature index."""

    match target:
        case DatasetTarget():
            return ("package", None, None, None)
        case LayerTarget(layer=layer):
            return ("layer", layer, None, None)
        case FieldTarget(layer=layer, field=field):
            return ("field", layer, field, None)
        case FeatureTarget(layer=layer, index=index):
            return ("feature", layer, None, index)
        case _:
            assert_never(target)


def _target_document(target: FindingTarget) -> dict[str, object]:
    kind, layer, field, feature_index = _target_columns(target)
    document: dict[str, object] = {"kind": kind}
    if layer is not None:
        document["layer"] = layer
    if field is not None:
        document["field"] = field
    if feature_index is not None:
        document["feature_ref"] = {"index": feature_index}
    return document


def _details_document(details: Mapping[str, object]) -> Mapping[str, object]:
    source_type = details.get("actual_source_type")
    if not isinstance(source_type, SourceType):
        return details
    return {key: value for key, value in details.items() if key != "actual_source_type"} | {
        "actual_ogr_type": source_type.name,
        "actual_ogr_subtype": source_type.subtype,
    }


def _summary_document(summary: ResultSummary) -> dict[str, object]:
    return {
        "rules_declared": summary.rules_declared,
        "rules_completed": summary.rules_completed,
        "rules_not_evaluated": summary.rules_not_evaluated,
        "findings_total": summary.findings_total,
        "findings_blocking": summary.findings_blocking,
        "findings_info": summary.findings_info,
        "findings_warning": summary.findings_warning,
        "findings_error": summary.findings_error,
        "findings_critical": summary.findings_critical,
    }


def _finding_row(finding: Finding) -> _FindingRow:
    return _FindingRow(
        columns=(
            finding.finding_id,
            finding.rule_id,
            finding.severity.value,
            finding.message,
            finding.suggested_action,
            *_target_columns(finding.target),
            canonical_json_bytes(_target_document(finding.target)).decode("utf-8"),
            canonical_json_bytes(_details_document(finding.details)).decode("utf-8"),
        ),
        point=finding.diagnostic_geometry,
    )
