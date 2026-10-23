#!/usr/bin/env python3
"""Automated driver for the geolint UAT scenarios (deterministic part).

Usage:
  run_uat.py PACKAGE_DIR OUTPUT_DIR [--geolint "uv run geolint"] [--repo PATH]
For each scenario it runs the CLI, compares the exit code and key result fields,
writes JSON/GPKG to OUTPUT_DIR and prints a Markdown table
(ready to paste into the results sheet). Driver exit code: 0 when everything matches.
"""

from __future__ import annotations

import argparse
import filecmp
import json
import shlex
import subprocess
import sys
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("pkg", type=Path)
ap.add_argument("out", type=Path)
ap.add_argument("--geolint", default="uv run geolint")
ap.add_argument("--repo", type=Path, default=Path.cwd())
args = ap.parse_args()
D, C, OUT = args.pkg / "data", args.pkg / "contracts", args.out
OUT.mkdir(parents=True, exist_ok=True)
GOLD = args.repo / "tests/conformance/v1/expected-json"
GL = shlex.split(args.geolint)

# result: (exit, verdict, [(rule_id, severity, target.kind, details.reason|None)],
#         not_evaluated[, golden])
R = lambda e, v, f=(), ne=0, g=None: ("result", e, v, list(f), ne, g)  # noqa: E731
# error: (exit, kind, code, category|None, {key: value in details})
E = lambda e, k, c, cat=None, d=None: ("error", e, k, c, cat, d or {})  # noqa: E731
F = lambda rule, sev, kind, reason=None: (rule, sev, kind, reason)  # noqa: E731

# id, dataset, contract, extra arguments, expectation
S = [
    # --- happy path
    ("HP-01", "baseline.gpkg", "c00_reference.yml", [], R(0, "pass", g="baseline_gpkg.json")),
    ("HP-02", "baseline.zip", "c00_reference.yml", [], R(0, "pass", g="baseline_zip.json")),
    (
        "HP-05a",
        "baseline.gpkg",
        "c_missing_layer_info.yml",
        [],
        R(0, "pass", [F("absent_layer", "info", "layer")], g="missing_layer_info.json"),
    ),
    (
        "HP-05b",
        "baseline.gpkg",
        "c_missing_layer_warning.yml",
        [],
        R(0, "pass", [F("absent_layer", "warning", "layer")], g="missing_layer_warning.json"),
    ),
    # --- rule types: pass / fail
    ("RT-01p", "baseline.gpkg", "r01_required_layers.yml", [], R(0, "pass")),
    (
        "RT-01f",
        "only_lines.gpkg",
        "r01_required_layers.yml",
        [],
        R(1, "fail", [F("required_layers", "error", "layer")]),
    ),
    ("RT-02p", "baseline.gpkg", "r02_required_columns.yml", [], R(0, "pass")),
    (
        "RT-02f",
        "baseline.gpkg",
        "c_missing_column.yml",
        [],
        R(1, "fail", [F("absent_column", "error", "field")], g="missing_column.json"),
    ),
    ("RT-03p", "baseline.gpkg", "r03_field_types_string.yml", [], R(0, "pass")),
    (
        "RT-03f",
        "baseline.gpkg",
        "r03b_field_types_integer.yml",
        [],
        R(1, "fail", [F("line_id_type", "error", "field")]),
    ),
    (
        "RT-03g",
        "int_line_id.gpkg",
        "r03_field_types_string.yml",
        [],
        R(1, "fail", [F("line_id_type", "error", "field")]),
    ),
    ("RT-03i", "int_line_id.gpkg", "r03b_field_types_integer.yml", [], R(0, "pass")),
    ("RT-04p", "baseline.gpkg", "r04_unique_reject.yml", [], R(0, "pass")),
    (
        "RT-04f",
        "duplicate_id.gpkg",
        "r04_unique_reject.yml",
        [],
        R(1, "fail", [F("line_ids_unique", "error", "feature")] * 2),
    ),
    (
        "RT-04n",
        "null_line_id.gpkg",
        "r04_unique_reject.yml",
        [],
        R(1, "fail", [F("line_ids_unique", "error", "feature")]),
    ),
    ("RT-04i", "null_line_id.gpkg", "r04b_unique_ignore.yml", [], R(0, "pass")),
    ("RT-05p", "baseline.gpkg", "r05_crs_present.yml", [], R(0, "pass")),
    (
        "RT-05f",
        "missing_line_crs.zip",
        "r05_crs_present.yml",
        [],
        R(1, "fail", [F("lines_crs_present", "error", "layer", "missing")]),
    ),
    (
        "RT-05u",
        "zip_bad_prj.zip",
        "r05_crs_present.yml",
        [],
        R(1, "fail", [F("lines_crs_present", "error", "layer", "unusable")]),
    ),
    ("RT-06p", "baseline.gpkg", "r06_crs_matches.yml", [], R(0, "pass")),
    (
        "RT-06f",
        "mismatched_crs.gpkg",
        "r06_crs_matches.yml",
        [],
        R(1, "fail", [F("lines_crs_matches", "error", "layer")]),
    ),
    ("RT-06w", "wgs84_lines.gpkg", "r13_wgs84_crs.yml", [], R(0, "pass")),
    ("RT-07p", "baseline.gpkg", "r07_geometry_not_empty.yml", [], R(0, "pass")),
    (
        "RT-07n",
        "null_line.gpkg",
        "r07_geometry_not_empty.yml",
        [],
        R(1, "fail", [F("lines_geometry_not_empty", "error", "feature", "null")]),
    ),
    (
        "RT-07e",
        "empty_geometry.gpkg",
        "r07_geometry_not_empty.yml",
        [],
        R(1, "fail", [F("lines_geometry_not_empty", "error", "feature", "empty")]),
    ),
    ("RT-08p", "baseline.gpkg", "r08_geometry_valid.yml", [], R(0, "pass")),
    (
        "RT-08f",
        "invalid_line.gpkg",
        "r08_geometry_valid.yml",
        [],
        R(1, "fail", [F("lines_geometry_valid", "error", "feature", "invalid")]),
    ),
    ("RT-08z", "z_geometry.gpkg", "r08_geometry_valid.yml", [], R(0, "pass")),
    ("RT-09p", "baseline.gpkg", "r09_coordinate_range.yml", [], R(0, "pass")),
    (
        "RT-09f",
        "outside_boundary.gpkg",
        "r09_coordinate_range.yml",
        [],
        R(1, "fail", [F("lines_coordinate_range", "error", "feature", "out_of_range")]),
    ),
    (
        "RT-09g",
        "baseline.gpkg",
        "c_boundary_narrow.yml",
        [],
        R(
            1,
            "fail",
            [F("lines_coordinate_range", "error", "feature", "out_of_range")] * 2,
            g="boundary_narrow.json",
        ),
    ),
    ("RT-10p", "baseline.gpkg", "r10_within_boundary.yml", [], R(0, "pass")),
    (
        "RT-10f",
        "outside_boundary.gpkg",
        "r10_within_boundary.yml",
        [],
        R(1, "fail", [F("lines_within_boundary", "error", "feature", "outside_boundary")]),
    ),
    (
        "RT-10g",
        "baseline.gpkg",
        "c_boundary_wkt.yml",
        [],
        R(
            1,
            "fail",
            [F("lines_within_boundary", "error", "feature", "outside_boundary")],
            g="boundary_wkt.json",
        ),
    ),
    ("RT-11p", "baseline.gpkg", "r11_endpoint_near_feature.yml", [], R(0, "pass")),
    (
        "RT-11f",
        "far_endpoints.gpkg",
        "r11_endpoint_near_feature.yml",
        [],
        R(1, "fail", [F("endpoints_near_points", "error", "feature")]),
    ),
    ("RT-11e", "far_endpoints.gpkg", "r11b_endpoint_loose.yml", [], R(0, "pass")),
    (
        "RT-11s",
        "baseline.gpkg",
        "c_endpoint_strict.yml",
        [],
        R(
            1,
            "fail",
            [F("endpoints_near_points", "error", "feature")] * 4,
            g="endpoint_strict.json",
        ),
    ),
    (
        "RT-11c",
        "closed_and_polygon_lines.gpkg",
        "r11_endpoint_near_feature.yml",
        [],
        R(
            1,
            "fail",
            [
                F("endpoints_near_points", "error", "feature", "closed_line"),
                F("endpoints_near_points", "error", "feature", "nonlinear_geometry"),
            ],
        ),
    ),
    # --- severity
    (
        "SEV-01",
        "baseline.gpkg",
        "r12_severity_warning_only.yml",
        [],
        R(0, "pass", [F("optional_extra_layer", "warning", "layer")]),
    ),
    (
        "SEV-02",
        "baseline.gpkg",
        "r12b_severity_critical.yml",
        [],
        R(1, "fail", [F("optional_extra_layer", "critical", "layer")]),
    ),
    (
        "SEV-03",
        "baseline.gpkg",
        "c_missing_layer_critical.yml",
        [],
        R(1, "fail", [F("absent_layer", "critical", "layer")], g="missing_layer_critical.json"),
    ),
    # --- dependencies / not_evaluated
    (
        "DEP-01",
        "mismatched_crs.gpkg",
        "c00_reference.yml",
        [],
        R(1, "fail", [F("lines_crs_matches", "error", "layer")], 3, "mismatched_crs.json"),
    ),
    (
        "DEP-02",
        "missing_line_crs.zip",
        "c00_reference.yml",
        [],
        R(
            1,
            "fail",
            [F("lines_crs_present", "error", "layer", "missing")],
            4,
            "missing_line_crs.json",
        ),
    ),
    (
        "DEP-03",
        "only_lines.gpkg",
        "c00_reference.yml",
        [],
        R(1, "fail", [F("required_layers", "error", "layer")], 5),
    ),
    (
        "DEP-04",
        "null_line.gpkg",
        "c00_reference.yml",
        [],
        R(
            1,
            "fail",
            [F("lines_geometry_not_empty", "error", "feature", "null")],
            0,
            "null_line.json",
        ),
    ),
    (
        "DEP-05",
        "invalid_line.gpkg",
        "c00_reference.yml",
        [],
        R(
            1,
            "fail",
            [F("lines_geometry_valid", "error", "feature", "invalid")],
            0,
            "invalid_line.json",
        ),
    ),
    (
        "DEP-06",
        "duplicate_id.gpkg",
        "c00_reference.yml",
        [],
        R(1, "fail", [F("line_ids_unique", "error", "feature")] * 2, 0, "duplicate_id.json"),
    ),
    # --- data: specific datasets
    ("GEO-01", "empty_features.gpkg", "c00_reference.yml", [], R(0, "pass")),
    ("GEO-02", "z_geometry.gpkg", "c00_reference.yml", [], R(0, "pass")),
    (
        "GEO-03",
        "empty_geometry.gpkg",
        "c00_reference.yml",
        [],
        R(1, "fail", [F("lines_geometry_not_empty", "error", "feature", "empty")]),
    ),
    # --- technical data failures
    (
        "DAT-01",
        "plain_sqlite.db",
        "c00_reference.yml",
        [],
        E(4, "technical_failure", "unsupported_dataset_artifact_format", "unsupported_format"),
    ),
    (
        "DAT-02",
        "not_a_dataset.txt",
        "c00_reference.yml",
        [],
        E(4, "technical_failure", "unsupported_dataset_artifact_format", "unsupported_format"),
    ),
    (
        "DAT-03",
        "unsupported.bin",
        "c00_reference.yml",
        [],
        E(4, "technical_failure", "unsupported_dataset_artifact_format", "unsupported_format"),
    ),
    (
        "DAT-04",
        "malformed.gpkg",
        "c00_reference.yml",
        [],
        E(
            2,
            "technical_failure",
            "dataset_artifact_unreadable",
            "unreadable_input",
            {"format": "geopackage"},
        ),
    ),
    (
        "DAT-05",
        "truncated.zip",
        "c00_reference.yml",
        [],
        E(
            2,
            "technical_failure",
            "dataset_artifact_unreadable",
            "unreadable_input",
            {"format": "shapefile_zip"},
        ),
    ),
    (
        "DAT-06",
        "incomplete.zip",
        "c00_reference.yml",
        [],
        E(
            2,
            "technical_failure",
            "dataset_artifact_unreadable",
            "unreadable_input",
            {"reason": "incomplete_shapefile"},
        ),
    ),
    (
        "DAT-07",
        "unsafe.zip",
        "c00_reference.yml",
        [],
        E(
            2,
            "technical_failure",
            "dataset_artifact_unreadable",
            "unreadable_input",
            {"reason": "unsafe_archive_member"},
        ),
    ),
    (
        "DAT-08",
        "zip_extra_member.zip",
        "c00_reference.yml",
        [],
        E(
            2,
            "technical_failure",
            "dataset_artifact_unreadable",
            "unreadable_input",
            {"reason": "unsupported_archive_member"},
        ),
    ),
    (
        "DAT-09",
        "empty_file.gpkg",
        "c00_reference.yml",
        [],
        E(2, "dataset_artifact_access_failure", "dataset_artifact_access_failed"),
    ),
    (
        "DAT-10",
        "nie_istnieje.gpkg",
        "c00_reference.yml",
        [],
        E(2, "dataset_artifact_access_failure", "dataset_artifact_access_failed"),
    ),
    # --- limits
    (
        "LIM-01",
        "duplicate_id.gpkg",
        "c00_reference.yml",
        ["--limit", "max_findings=1"],
        E(
            2,
            "technical_failure",
            "validation_work_limit_exceeded",
            "limit_exceeded",
            {"limit": "max_findings", "configured_value": 1},
        ),
    ),
    (
        "LIM-02",
        "duplicate_id.gpkg",
        "c00_reference.yml",
        ["--limit", "max_findings=2"],
        R(1, "fail", [F("line_ids_unique", "error", "feature")] * 2),
    ),
    (
        "LIM-03",
        "baseline.gpkg",
        "c00_reference.yml",
        ["--limit", "max_layers=1"],
        E(
            2,
            "technical_failure",
            "validation_work_limit_exceeded",
            "limit_exceeded",
            {"limit": "max_layers"},
        ),
    ),
    (
        "LIM-04",
        "baseline.gpkg",
        "c00_reference.yml",
        ["--limit", "max_source_bytes=77823"],
        E(
            2,
            "technical_failure",
            "validation_work_limit_exceeded",
            "limit_exceeded",
            {"limit": "max_source_bytes"},
        ),
    ),
    (
        "LIM-05",
        "baseline.gpkg",
        "c00_reference.yml",
        ["--limit", "max_source_bytes=77824"],
        R(0, "pass"),
    ),
    (
        "LIM-06",
        "baseline.gpkg",
        "c00_reference.yml",
        ["--max-elapsed-seconds", "0.000001"],
        E(
            2,
            "technical_failure",
            "validation_deadline_exceeded",
            "limit_exceeded",
            {"limit": "max_elapsed_seconds"},
        ),
    ),
    (
        "LIM-07",
        "baseline.gpkg",
        "c00_reference.yml",
        ["--limit", "foo=1"],
        E(64, "cli_configuration_error", "invalid_execution_profile"),
    ),
    (
        "LIM-08",
        "baseline.gpkg",
        "c00_reference.yml",
        ["--limit", "max_findings=0"],
        E(64, "cli_configuration_error", "invalid_execution_profile"),
    ),
    (
        "LIM-09",
        "baseline.gpkg",
        "c00_reference.yml",
        ["--max-elapsed-seconds", "0"],
        E(64, "cli_configuration_error", "invalid_execution_profile"),
    ),
    (
        "LIM-10",
        "baseline.gpkg",
        "c00_reference.yml",
        ["--limit", "max_features_per_layer=10", "--limit", "max_total_features=5"],
        E(64, "cli_configuration_error", "invalid_execution_profile"),
    ),
    (
        "LIM-11",
        "baseline.gpkg",
        "c00_reference.yml",
        ["--execution-profile", str(OUT / "nie_istnieje.json")],
        E(64, "cli_configuration_error", "invalid_execution_profile"),
    ),
]

# invalid contracts: file -> diagnostic codes that MUST appear (others allowed)
CONTRACT_CODES = {
    "x01_malformed_yaml.yml": ["malformed_yaml"],
    "x02_alias.yml": ["forbidden_yaml_alias"],
    "x03_forbidden_tag.yml": ["forbidden_yaml_tag"],
    "x04_unknown_field.yml": ["unknown_field"],
    "x05_schema_version_2.yml": ["unsupported_schema_version"],
    "x06_missing_expected_crs.yml": ["missing_required_field"],
    "x07_lowercase_epsg.yml": ["invalid_expected_crs"],
    "x08_version_not_semver.yml": ["invalid_contract_version"],
    "x09_unknown_rule_type.yml": ["unknown_rule_type"],
    "x10_bad_severity.yml": ["invalid_rule_severity"],
    "x11_duplicate_rule_id.yml": ["duplicate_rule_id"],
    "x12_empty_rules.yml": ["missing_rules"],
    "x13_missing_boundary.yml": ["missing_boundary"],
    "x14_bad_bbox.yml": ["invalid_boundary"],
    "x15_wkt_not_polygon.yml": ["invalid_boundary"],
    "x16_endpoint_geographic_crs.yml": ["invalid_endpoint_crs"],
    "x17_non_blocking_provider.yml": ["non_blocking_prerequisite_provider"],
    "x18_missing_provider.yml": ["missing_prerequisite_provider"],
    "x19_repeated_selector.yml": ["repeated_rule_selector"],
    "x20_max_distance_zero.yml": ["invalid_max_distance"],
    "x21_bad_expected_type.yml": ["invalid_expected_type"],
    "x22_bad_null_policy.yml": ["invalid_null_policy"],
    "x23_duplicate_key.yml": ["duplicate_key"],
    "x24_two_documents.yml": ["multiple_documents"],
    "x25_invalid_utf8.yml": ["invalid_utf8"],
    "x26_unknown_rule_config_key.yml": ["unknown_field"],
    "x27_bad_contract_id.yml": ["invalid_contract_id"],
    "x28_missing_suggested_action.yml": ["missing_required_field"],
    "x30_boolean_scalar.yml": ["forbidden_yaml_tag"],
}
for i, (name, codes) in enumerate(CONTRACT_CODES.items(), 1):
    S.append((f"CTR-{i:02d}", "baseline.gpkg", name, [], ("contract", codes)))
S.append(
    (
        "CTR-30",
        "baseline.gpkg",
        "x29_empty_file.yml",
        [],
        E(3, "contract_access_failure", "contract_access_failed"),
    )
)
S.append(
    (
        "CTR-31",
        "baseline.gpkg",
        "nie_istnieje.yml",
        [],
        E(3, "contract_access_failure", "contract_access_failed"),
    )
)
S.append(
    (
        "CTR-32",
        "unsupported.bin",
        "x10_bad_severity.yml",
        [],
        ("contract", ["invalid_rule_severity"]),
    )
)


def run(sid, data, contract, extra, expect):
    json_path, gpkg_path = OUT / f"{sid}.json", OUT / f"{sid}.gpkg"
    for p in (json_path, gpkg_path):
        p.unlink(missing_ok=True)
    cmd = [
        *GL,
        "validate",
        str(D / data),
        "-c",
        str(C / contract),
        "--json",
        str(json_path),
        "--findings",
        str(gpkg_path),
        "--status",
        "never",
        "--error-format",
        "json",
        *extra,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    family = expect[0]
    problems: list[str] = []
    note = ""
    if family == "result":
        _, exit_code, verdict, findings, ne, golden = expect
        if proc.returncode != exit_code:
            problems.append(f"exit {proc.returncode} != {exit_code}: {proc.stderr[:120]}")
        else:
            doc = json.loads(json_path.read_bytes())
            got = [
                (f["rule_id"], f["severity"], f["target"]["kind"], f["details"].get("reason"))
                for f in doc["findings"]
            ]
            if doc["verdict"] != verdict:
                problems.append(f"verdict {doc['verdict']}")
            if got != findings:
                problems.append(f"findings {got}")
            if doc["summary"]["rules_not_evaluated"] != ne:
                problems.append(f"not_evaluated {doc['summary']['rules_not_evaluated']} != {ne}")
            if golden and not filecmp.cmp(json_path, GOLD / golden, shallow=False):
                problems.append(f"JSON differs from {golden} (allowed outside the certified stack)")
            if not gpkg_path.exists():
                problems.append("findings.gpkg missing")
            note = f"{doc['summary']['findings_total']} findings, NE={ne}"
    else:
        diag = json.loads(proc.stderr.strip().splitlines()[-1]) if proc.stderr.strip() else {}
        if json_path.exists() or gpkg_path.exists():
            problems.append("artifact written despite failure")
        if family == "contract":
            codes = {d["code"] for d in diag.get("details", {}).get("diagnostics", [])}
            if proc.returncode != 3 or diag.get("kind") != "contract_validation_failure":
                problems.append(f"exit {proc.returncode}, kind {diag.get('kind')}")
            missing = [c for c in expect[1] if c not in codes]
            if missing:
                problems.append(f"missing codes {missing}, got {sorted(codes)}")
            note = ",".join(sorted(codes))
        else:
            _, exit_code, kind, code, category, details = expect
            if proc.returncode != exit_code:
                problems.append(f"exit {proc.returncode} != {exit_code}: {proc.stderr[:120]}")
            if diag.get("kind") != kind or diag.get("code") != code:
                problems.append(f"kind/code {diag.get('kind')}/{diag.get('code')}")
            if category and diag.get("category") != category:
                problems.append(f"category {diag.get('category')}")
            for key, value in details.items():
                if diag.get("details", {}).get(key) != value:
                    problems.append(f"details.{key}={diag.get('details', {}).get(key)}")
            note = f"{kind}/{code}" + (f"/{diag.get('details')}" if diag.get("details") else "")
    return not problems, note, "; ".join(problems)


print("| ID | Data | Contract | Status | Observation |\n|---|---|---|---|---|")
bad = 0
for sid, data, contract, extra, expect in S:
    ok, note, problem = run(sid, data, contract, extra, expect)
    bad += not ok
    print(f"| {sid} | `{data}` | `{contract}` | {'PASS' if ok else 'FAIL'} | {problem or note} |")
print(f"\nTOTAL: {len(S)} scenarios, mismatched: {bad}", file=sys.stderr)
sys.exit(1 if bad else 0)
