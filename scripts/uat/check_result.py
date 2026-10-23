#!/usr/bin/env python3
"""Check a result JSON (result_schema_version 2) and, optionally, a Findings GeoPackage.

Usage: check_result.py result.json [findings.gpkg]
Exit code 0 = all checks passed, 1 = at least one check failed.
The checks are derived from src/geolint_core/_result_schema.py (document shape) and
from the invariants in src/geolint_core/_validation_result.py (result consistency).
"""

import hashlib
import json
import sqlite3
import sys

TOP = ["findings", "provenance", "result_schema_version", "rule_outcomes", "summary", "verdict"]
PROV = [
    "compatibility_fingerprint",
    "compatibility_manifest",
    "dataset_artifact_sha256",
    "details",
    "engine_build_sha256",
    "engine_name",
    "engine_version",
    "validation_contract_sha256",
]
DETAILS = [
    "dataset_artifact_format",
    "geometry_crs",
    "validation_contract_id",
    "validation_contract_schema_version",
    "validation_contract_version",
]
OUTCOME = ["finding_count", "root_blocking_finding_ids", "rule_id", "status"]
FINDING = [
    "details",
    "diagnostic_geometry",
    "finding_id",
    "message",
    "rule_id",
    "severity",
    "suggested_action",
    "target",
]
SUMMARY = [
    "findings_blocking",
    "findings_critical",
    "findings_error",
    "findings_info",
    "findings_total",
    "findings_warning",
    "rules_completed",
    "rules_declared",
    "rules_not_evaluated",
]
BLOCKING = {"error", "critical"}
failures: list[str] = []


def check(condition: bool, message: str) -> None:
    print(("OK    " if condition else "FAIL  ") + message)
    if not condition:
        failures.append(message)


with open(sys.argv[1], "rb") as result_file:
    raw = result_file.read()
check(not raw.startswith(b"\xef\xbb\xbf"), "no BOM")
check(not raw.endswith(b"\n"), "no trailing newline")
doc = json.loads(raw)
check(sorted(doc) == TOP, "top-level keys")
check(doc["result_schema_version"] == 2, "result_schema_version == 2")
check(doc["verdict"] in ("pass", "fail"), "verdict in {pass, fail}")
check(sorted(doc["provenance"]) == PROV, "provenance keys")
check(sorted(doc["provenance"]["details"]) == DETAILS, "provenance.details keys")
check(
    doc["provenance"]["details"]["dataset_artifact_format"] in ("geopackage", "shapefile_zip"),
    "dataset_artifact_format in {geopackage, shapefile_zip}",
)
for key in ("dataset_artifact_sha256", "validation_contract_sha256", "engine_build_sha256"):
    value = doc["provenance"][key]
    check(
        value.startswith("sha256:") and len(value) == 71,
        f"provenance.{key} has the form sha256:<64 hex>",
    )
check(all(sorted(o) == OUTCOME for o in doc["rule_outcomes"]), "rule_outcomes[] keys")
check(all(sorted(f) == FINDING for f in doc["findings"]), "findings[] keys")
check(sorted(doc["summary"]) == SUMMARY, "summary keys")

findings, summary = doc["findings"], doc["summary"]
check(
    [f["finding_id"] for f in findings] == [f"F{i:06d}" for i in range(1, len(findings) + 1)],
    "finding_id sequential F000001...",
)
check(
    all(f["target"]["kind"] in ("dataset", "layer", "field", "feature") for f in findings),
    "target.kind in vocabulary",
)
check(
    all(f["severity"] in ("info", "warning", "error", "critical") for f in findings),
    "severity in vocabulary",
)
blocking = sum(f["severity"] in BLOCKING for f in findings)
check(summary["findings_total"] == len(findings), "summary.findings_total == number of findings")
check(
    summary["findings_blocking"] == blocking,
    "summary.findings_blocking == number of blocking findings",
)
for sev in ("info", "warning", "error", "critical"):
    check(
        summary[f"findings_{sev}"] == sum(f["severity"] == sev for f in findings),
        f"summary.findings_{sev}",
    )
check(
    doc["verdict"] == ("fail" if blocking else "pass"),
    "verdict == FAIL <=> a blocking finding exists",
)
outcomes = doc["rule_outcomes"]
check(
    summary["rules_declared"] == len(outcomes), "summary.rules_declared == number of rule_outcomes"
)
check(
    summary["rules_completed"] + summary["rules_not_evaluated"] == len(outcomes),
    "completed + not_evaluated == declared",
)
check(
    all(
        o["finding_count"] == sum(f["rule_id"] == o["rule_id"] for f in findings) for o in outcomes
    ),
    "rule_outcomes[].finding_count matches findings",
)
ids = {f["finding_id"] for f in findings if f["severity"] in BLOCKING}
check(
    all(set(o["root_blocking_finding_ids"]) <= ids for o in outcomes),
    "root_blocking_finding_ids point to blocking findings",
)
check(
    all((o["status"] == "not_evaluated") == bool(o["root_blocking_finding_ids"]) for o in outcomes),
    "status not_evaluated <=> non-empty root_blocking_finding_ids",
)

if len(sys.argv) > 2:
    db = sqlite3.connect(f"file:{sys.argv[2]}?mode=ro", uri=True)
    check(
        db.execute("PRAGMA integrity_check").fetchone() == ("ok",), "GPKG: PRAGMA integrity_check"
    )
    check(
        db.execute("PRAGMA application_id").fetchone() == (1196437808,),
        "GPKG: application_id == GPKG",
    )
    row = db.execute(
        "SELECT artifact_schema_version, result_schema_version, verdict, result_sha256, "
        "dataset_artifact_sha256, validation_contract_sha256 FROM validation_result"
    ).fetchall()
    check(len(row) == 1, "GPKG: validation_result has exactly 1 row")
    art, res, verdict, rsha, dsha, csha = row[0]
    check((art, res) == (2, 2), "GPKG: artifact_schema_version == 2 and result_schema_version == 2")
    check(verdict == doc["verdict"], "GPKG: verdict matches JSON")
    check(
        rsha == "sha256:" + hashlib.sha256(raw).hexdigest(),
        "GPKG: result_sha256 == sha256 of the JSON file",
    )
    check(
        dsha == doc["provenance"]["dataset_artifact_sha256"],
        "GPKG: dataset_artifact_sha256 matches JSON",
    )
    check(
        csha == doc["provenance"]["validation_contract_sha256"],
        "GPKG: validation_contract_sha256 matches JSON",
    )
    rows = db.execute(
        "SELECT finding_id, rule_id, severity, target_kind, layer_name, field_name, "
        "feature_index, geom IS NOT NULL FROM findings ORDER BY fid"
    ).fetchall()
    check(len(rows) == len(findings), "GPKG: findings row count == number of findings in JSON")
    check(
        [r[0] for r in rows] == [f["finding_id"] for f in findings],
        "GPKG: finding_id order as in JSON",
    )
    check(
        [r[3] for r in rows] == [f["target"]["kind"] for f in findings],
        "GPKG: target_kind as in JSON",
    )
    check(
        [bool(r[7]) for r in rows] == [f["diagnostic_geometry"] is not None for f in findings],
        "GPKG: geom NOT NULL <=> diagnostic_geometry != null",
    )

print("\nRESULT:", "PASSED" if not failures else f"FAILED ({len(failures)} checks)")
sys.exit(1 if failures else 0)
