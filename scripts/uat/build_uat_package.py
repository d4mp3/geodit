#!/usr/bin/env python
"""Build the geolint UAT package: datasets (GeoPackage/ZIP) and YAML contracts.

Usage: build_uat_package.py TARGET_DIR [--repo REPO_PATH]
Requires the project environment's interpreter (pyogrio, shapely, numpy).
"""

from __future__ import annotations

import argparse
import shutil
import sqlite3
import zipfile
from pathlib import Path

import numpy as np
import pyogrio.raw
from shapely import to_wkb
from shapely.geometry import LineString, Point, Polygon

BOUNDARY_WKT = "POLYGON ((0 0, 10 0, 10 10, 0 10, 0 6, 2 5, 0 4, 0 0))"

# --------------------------------------------------------------------------- data


def _wkb(geometries):
    return np.asarray([to_wkb(g) if g is not None else None for g in geometries], dtype=object)


def _write(
    path: Path,
    layer: str,
    geometries,
    fields: dict,
    *,
    crs="EPSG:2180",
    geometry_type="Unknown",
    driver="GPKG",
) -> None:
    pyogrio.raw.write(
        path,
        _wkb(geometries),
        [np.asarray(v, dtype=object) for v in fields.values()],
        list(fields),
        layer=layer if driver == "GPKG" else None,
        driver=driver,
        geometry_type=geometry_type,
        crs=crs,
        append=driver == "GPKG" and path.exists(),
        layer_options={"SPATIAL_INDEX": "NO"} if driver == "GPKG" else None,
    )


LINES_OK = [LineString([(0, 0), (10, 0)]), LineString([(0, 10), (10, 10)])]
POINTS_OK = [Point(0, 1), Point(10, 1), Point(0, 9), Point(10, 9)]


def gpkg(
    path: Path,
    *,
    lines=LINES_OK,
    line_ids=("A", "B"),
    points=POINTS_OK,
    lines_crs="EPSG:2180",
    points_crs="EPSG:2180",
    line_geom_type="Unknown",
    line_id_values=None,
) -> None:
    path.unlink(missing_ok=True)
    ids = list(line_id_values) if line_id_values is not None else list(line_ids)
    _write(path, "lines", lines, {"line_id": ids}, crs=lines_crs, geometry_type=line_geom_type)
    _write(
        path,
        "points",
        points,
        {"point_id": [f"P{i + 1}" for i in range(len(points))]},
        crs=points_crs,
        geometry_type="Point",
    )


def shapefile_zip(path: Path, work: Path, *, extra_members=(), bad_prj=False) -> None:
    work.mkdir(parents=True, exist_ok=True)
    members: list[Path] = []
    for layer, geoms, field, values in (
        ("lines", LINES_OK, "line_id", ["A", "B"]),
        ("points", POINTS_OK, "point_id", ["P1", "P2", "P3", "P4"]),
    ):
        shp = work / f"{layer}.shp"
        _write(
            shp,
            layer,
            geoms,
            {field: values},
            geometry_type="LineString" if layer == "lines" else "Point",
            driver="ESRI Shapefile",
        )
        members += sorted(work.glob(f"{layer}.*"))
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for member in members:
            if bad_prj and member.name == "lines.prj":
                archive.writestr("lines.prj", "NOT A WKT")
            else:
                archive.write(member, member.name)
        for name, payload in extra_members:
            archive.writestr(name, payload)


def build_data(out: Path, repo: Path) -> None:
    data = out / "data"
    data.mkdir(parents=True, exist_ok=True)
    fixtures = repo / "tests/conformance/v1/packages"
    for name in (
        "baseline.gpkg",
        "baseline.zip",
        "duplicate_id.gpkg",
        "null_line.gpkg",
        "invalid_line.gpkg",
        "mismatched_crs.gpkg",
        "missing_line_crs.zip",
        "malformed.gpkg",
        "incomplete.zip",
        "unsafe.zip",
        "unsupported.bin",
    ):
        shutil.copyfile(fixtures / name, data / name)

    gpkg(data / "empty_geometry.gpkg", lines=[LineString([(0, 0), (10, 0)]), LineString()])
    gpkg(data / "null_line_id.gpkg", line_id_values=["A", None])
    gpkg(
        data / "closed_and_polygon_lines.gpkg",
        lines=[
            LineString([(1, 1), (5, 1), (5, 5), (1, 1)]),
            Polygon([(1, 1), (4, 1), (4, 4), (1, 1)]),
        ],
    )
    gpkg(
        data / "z_geometry.gpkg",
        lines=[LineString([(0, 0, 5), (10, 0, 5)]), LineString([(0, 10, 5), (10, 10, 5)])],
    )
    gpkg(
        data / "outside_boundary.gpkg",
        lines=[LineString([(0, 0), (10, 0)]), LineString([(0, 10), (12, 10)])],
    )
    gpkg(data / "far_endpoints.gpkg", points=[Point(0, 1), Point(10, 1), Point(0, 9), Point(10, 5)])
    gpkg(
        data / "wgs84_lines.gpkg",
        lines_crs="EPSG:4326",
        lines=[LineString([(19, 52), (19.1, 52)]), LineString([(19, 52.1), (19.1, 52.1)])],
    )
    path = data / "int_line_id.gpkg"  # line_id as integer
    path.unlink(missing_ok=True)
    pyogrio.raw.write(
        path,
        _wkb(LINES_OK),
        [np.asarray([1, 2], dtype=np.int64)],
        ["line_id"],
        layer="lines",
        driver="GPKG",
        geometry_type="LineString",
        crs="EPSG:2180",
        layer_options={"SPATIAL_INDEX": "NO"},
    )
    _write(path, "points", POINTS_OK, {"point_id": ["P1", "P2", "P3", "P4"]}, geometry_type="Point")

    # 'points' layer missing
    only_lines = data / "only_lines.gpkg"
    only_lines.unlink(missing_ok=True)
    _write(only_lines, "lines", LINES_OK, {"line_id": ["A", "B"]}, geometry_type="LineString")

    # empty layers (0 features)
    empty = data / "empty_features.gpkg"
    empty.unlink(missing_ok=True)
    _write(empty, "lines", [], {"line_id": []}, geometry_type="LineString")
    _write(empty, "points", [], {"point_id": []}, geometry_type="Point")

    work = out / "_work"
    shapefile_zip(data / "zip_extra_member.zip", work / "a", extra_members=[("README.txt", b"hi")])
    shapefile_zip(data / "zip_bad_prj.zip", work / "b", bad_prj=True)
    shutil.rmtree(work, ignore_errors=True)

    # SQLite but not GeoPackage (Application ID != GPKG) -> unsupported format
    plain = data / "plain_sqlite.db"
    plain.unlink(missing_ok=True)
    with sqlite3.connect(plain) as db:
        db.execute("CREATE TABLE t(x)")
    (data / "not_a_dataset.txt").write_text("to nie jest zbior danych\n", encoding="utf-8")
    (data / "empty_file.gpkg").write_bytes(b"")
    (data / "truncated.zip").write_bytes((fixtures / "baseline.zip").read_bytes()[:900])

    # large dataset for performance/limit sanity checks
    n = 50_000
    rng = np.random.default_rng(20260101)
    xs = rng.uniform(0, 9.0, n)
    big = data / "large.gpkg"
    big.unlink(missing_ok=True)
    _write(
        big,
        "lines",
        [LineString([(float(x), 0.0), (float(x) + 0.5, 0.5)]) for x in xs],
        {"line_id": [f"L{i:06d}" for i in range(n)]},
        geometry_type="LineString",
    )
    _write(
        big,
        "points",
        [Point(float(x), 1.0) for x in xs],
        {"point_id": [f"P{i:06d}" for i in range(n)]},
        geometry_type="Point",
    )


# ----------------------------------------------------------------------- contracts

HEADER = """schema_version: 1
contract_id: uat-{cid}
contract_version: 1.0.0
expected_crs: {crs}
"""


def rule(rule_id, rtype, config, severity="error", action="fix data."):
    return (
        f"  - rule_id: {rule_id}\n    type: {rtype}\n    severity: {severity}\n"
        f"    suggested_action: {action}\n    config: {config}\n"
    )


def contract(cid, rules, *, crs="EPSG:2180", boundary=None):
    text = HEADER.format(cid=cid, crs=crs)
    if boundary:
        text += f"boundary: {boundary}\n"
    return text + "rules:\n" + "".join(rules)


LAYERS = rule("required_layers", "required_layers", "{layers: [lines, points]}")
COLS = rule("line_id_required", "required_columns", "{layer: lines, columns: [line_id]}")
CRS_P = rule("lines_crs_present", "crs_present", "{layer: lines}")
CRS_M = rule("lines_crs_matches", "crs_matches", "{layer: lines}")
NOT_EMPTY = rule("lines_geometry_not_empty", "geometry_not_empty", "{layer: lines}")
VALID = rule("lines_geometry_valid", "geometry_valid", "{layer: lines}")
BBOX = "{bbox: [0, 0, 10, 10]}"
WKT = f"{{wkt: '{BOUNDARY_WKT}'}}"

# a single-rule contract must include the fact providers its rule requires
VALID_CONTRACTS: dict[str, str] = {
    "r01_required_layers.yml": contract("r01", [LAYERS]),
    "r02_required_columns.yml": contract("r02", [LAYERS, COLS]),
    "r03_field_types_string.yml": contract(
        "r03",
        [
            LAYERS,
            COLS,
            rule(
                "line_id_type",
                "field_types",
                "{layer: lines, field: line_id, expected_type: string}",
            ),
        ],
    ),
    "r03b_field_types_integer.yml": contract(
        "r03b",
        [
            LAYERS,
            COLS,
            rule(
                "line_id_type",
                "field_types",
                "{layer: lines, field: line_id, expected_type: integer}",
            ),
        ],
    ),
    "r04_unique_reject.yml": contract(
        "r04",
        [
            LAYERS,
            COLS,
            rule(
                "line_ids_unique",
                "unique_values",
                "{layer: lines, field: line_id, null_policy: reject}",
            ),
        ],
    ),
    "r04b_unique_ignore.yml": contract(
        "r04b",
        [
            LAYERS,
            COLS,
            rule(
                "line_ids_unique",
                "unique_values",
                "{layer: lines, field: line_id, null_policy: ignore}",
            ),
        ],
    ),
    "r05_crs_present.yml": contract("r05", [LAYERS, CRS_P]),
    "r06_crs_matches.yml": contract("r06", [LAYERS, CRS_P, CRS_M]),
    "r07_geometry_not_empty.yml": contract("r07", [LAYERS, NOT_EMPTY]),
    "r08_geometry_valid.yml": contract("r08", [LAYERS, NOT_EMPTY, VALID]),
    "r09_coordinate_range.yml": contract(
        "r09",
        [
            LAYERS,
            CRS_P,
            CRS_M,
            NOT_EMPTY,
            VALID,
            rule("lines_coordinate_range", "coordinate_range", "{layer: lines}"),
        ],
        boundary=BBOX,
    ),
    "r10_within_boundary.yml": contract(
        "r10",
        [
            LAYERS,
            CRS_P,
            CRS_M,
            NOT_EMPTY,
            VALID,
            rule("lines_within_boundary", "within_boundary", "{layer: lines}"),
        ],
        boundary=WKT,
    ),
    "r11_endpoint_near_feature.yml": contract(
        "r11",
        [
            LAYERS,
            CRS_P,
            CRS_M,
            NOT_EMPTY,
            VALID,
            rule("points_crs_present", "crs_present", "{layer: points}"),
            rule("points_crs_matches", "crs_matches", "{layer: points}"),
            rule("points_geometry_not_empty", "geometry_not_empty", "{layer: points}"),
            rule("points_geometry_valid", "geometry_valid", "{layer: points}"),
            rule(
                "endpoints_near_points",
                "endpoint_near_feature",
                "{line_layer: lines, target_layer: points, max_distance_m: 1}",
            ),
        ],
    ),
    "r11b_endpoint_loose.yml": contract(
        "r11b",
        [
            LAYERS,
            CRS_P,
            CRS_M,
            NOT_EMPTY,
            VALID,
            rule("points_crs_present", "crs_present", "{layer: points}"),
            rule("points_crs_matches", "crs_matches", "{layer: points}"),
            rule("points_geometry_not_empty", "geometry_not_empty", "{layer: points}"),
            rule("points_geometry_valid", "geometry_valid", "{layer: points}"),
            rule(
                "endpoints_near_points",
                "endpoint_near_feature",
                "{line_layer: lines, target_layer: points, max_distance_m: 5}",
            ),
        ],
    ),
    "r12_severity_warning_only.yml": contract(
        "r12",
        [
            rule("required_layers", "required_layers", "{layers: [lines]}"),
            rule(
                "optional_extra_layer", "required_layers", "{layers: [extra]}", severity="warning"
            ),
        ],
    ),
    "r12b_severity_critical.yml": contract(
        "r12b",
        [
            rule("required_layers", "required_layers", "{layers: [lines]}"),
            rule(
                "optional_extra_layer", "required_layers", "{layers: [extra]}", severity="critical"
            ),
        ],
    ),
    "r13_wgs84_crs.yml": contract("r13", [LAYERS, CRS_P, CRS_M], crs="EPSG:4326"),
    "stress_light.yml": contract(
        "stress",
        [
            LAYERS,
            COLS,
            rule(
                "line_ids_unique",
                "unique_values",
                "{layer: lines, field: line_id, null_policy: reject}",
            ),
            rule("points_geometry_not_empty", "geometry_not_empty", "{layer: points}"),
            rule("points_geometry_valid", "geometry_valid", "{layer: points}"),
            NOT_EMPTY,
            VALID,
        ],
    ),
}

# each invalid contract: name -> (content, expected diagnostic code)
_MIN_RULE = rule("required_layers", "required_layers", "{layers: [lines]}")
_OK = contract("bad", [_MIN_RULE])
INVALID_CONTRACTS: dict[str, tuple[bytes, str]] = {
    "x01_malformed_yaml.yml": (b"schema_version: 1\nrules: [unclosed\n", "malformed_yaml"),
    "x02_alias.yml": (
        _OK.replace("schema_version: 1", "schema_version: &a 1")
        .replace("contract_version: 1.0.0", "contract_version: 1.0.0\nx: *a")
        .encode(),
        "forbidden_yaml_alias",
    ),
    "x03_forbidden_tag.yml": (
        _OK.replace(
            "expected_crs: EPSG:2180", "expected_crs: !!python/object/apply:os.getcwd []"
        ).encode(),
        "forbidden_yaml_tag",
    ),
    "x04_unknown_field.yml": (_OK.replace("rules:", "extra: 1\nrules:").encode(), "unknown_field"),
    "x05_schema_version_2.yml": (
        _OK.replace("schema_version: 1", "schema_version: 2").encode(),
        "unsupported_schema_version",
    ),
    "x06_missing_expected_crs.yml": (
        _OK.replace("expected_crs: EPSG:2180\n", "").encode(),
        "missing_required_field",
    ),
    "x07_lowercase_epsg.yml": (
        _OK.replace("EPSG:2180", "epsg:2180").encode(),
        "invalid_expected_crs",
    ),
    "x08_version_not_semver.yml": (
        _OK.replace("1.0.0", "1.0").encode(),
        "invalid_contract_version",
    ),
    "x09_unknown_rule_type.yml": (
        _OK.replace("type: required_layers", "type: no_such_rule").encode(),
        "unknown_rule_type",
    ),
    "x10_bad_severity.yml": (
        _OK.replace("severity: error", "severity: fatal").encode(),
        "invalid_rule_severity",
    ),
    "x11_duplicate_rule_id.yml": (
        contract(
            "bad",
            [
                _MIN_RULE,
                rule("required_layers", "required_columns", "{layer: lines, columns: [line_id]}"),
            ],
        ).encode(),
        "duplicate_rule_id",
    ),
    "x12_empty_rules.yml": (
        (HEADER.format(cid="bad", crs="EPSG:2180") + "rules: []\n").encode(),
        "missing_rules",
    ),
    "x13_missing_boundary.yml": (
        contract(
            "bad",
            [
                LAYERS,
                CRS_P,
                CRS_M,
                NOT_EMPTY,
                VALID,
                rule("lines_within_boundary", "within_boundary", "{layer: lines}"),
            ],
        ).encode(),
        "missing_boundary",
    ),
    "x14_bad_bbox.yml": (
        contract("bad", [_MIN_RULE], boundary="{bbox: [10, 0, 0, 10]}").encode(),
        "invalid_boundary",
    ),
    "x15_wkt_not_polygon.yml": (
        contract("bad", [_MIN_RULE], boundary="{wkt: 'POINT (1 1)'}").encode(),
        "invalid_boundary",
    ),
    "x16_endpoint_geographic_crs.yml": (
        contract(
            "bad",
            [
                LAYERS,
                CRS_P,
                CRS_M,
                NOT_EMPTY,
                VALID,
                rule("points_crs_present", "crs_present", "{layer: points}"),
                rule("points_crs_matches", "crs_matches", "{layer: points}"),
                rule("points_geometry_not_empty", "geometry_not_empty", "{layer: points}"),
                rule("points_geometry_valid", "geometry_valid", "{layer: points}"),
                rule(
                    "e",
                    "endpoint_near_feature",
                    "{line_layer: lines, target_layer: points, max_distance_m: 1}",
                ),
            ],
            crs="EPSG:4326",
        ).encode(),
        "invalid_endpoint_crs",
    ),
    "x17_non_blocking_provider.yml": (
        contract(
            "bad",
            [
                rule("required_layers", "required_layers", "{layers: [lines]}", severity="warning"),
                rule("line_id_required", "required_columns", "{layer: lines, columns: [line_id]}"),
            ],
        ).encode(),
        "non_blocking_prerequisite_provider",
    ),
    "x18_missing_provider.yml": (
        contract(
            "bad",
            [
                LAYERS,
                rule(
                    "line_id_type",
                    "field_types",
                    "{layer: lines, field: line_id, expected_type: string}",
                ),
            ],
        ).encode(),
        "missing_prerequisite_provider",
    ),
    "x19_repeated_selector.yml": (
        contract(
            "bad",
            [LAYERS, COLS, CRS_P, rule("lines_crs_present_2", "crs_present", "{layer: lines}")],
        ).encode(),
        "repeated_rule_selector",
    ),
    "x20_max_distance_zero.yml": (
        contract(
            "bad",
            [
                LAYERS,
                CRS_P,
                CRS_M,
                NOT_EMPTY,
                VALID,
                rule("points_crs_present", "crs_present", "{layer: points}"),
                rule("points_crs_matches", "crs_matches", "{layer: points}"),
                rule("points_geometry_not_empty", "geometry_not_empty", "{layer: points}"),
                rule("points_geometry_valid", "geometry_valid", "{layer: points}"),
                rule(
                    "e",
                    "endpoint_near_feature",
                    "{line_layer: lines, target_layer: points, max_distance_m: 0}",
                ),
            ],
        ).encode(),
        "invalid_max_distance",
    ),
    "x21_bad_expected_type.yml": (
        contract(
            "bad",
            [
                LAYERS,
                COLS,
                rule("t", "field_types", "{layer: lines, field: line_id, expected_type: number}"),
            ],
        ).encode(),
        "invalid_expected_type",
    ),
    "x22_bad_null_policy.yml": (
        contract(
            "bad",
            [
                LAYERS,
                COLS,
                rule("u", "unique_values", "{layer: lines, field: line_id, null_policy: maybe}"),
            ],
        ).encode(),
        "invalid_null_policy",
    ),
    "x23_duplicate_key.yml": (
        _OK.replace("contract_id: uat-bad", "contract_id: uat-bad\ncontract_id: uat-bad2").encode(),
        "duplicate_key",
    ),
    "x24_two_documents.yml": ((_OK + "---\nfoo: bar\n").encode(), "multiple_documents"),
    "x25_invalid_utf8.yml": (_OK.encode() + b"# \xff\xfe\n", "invalid_utf8"),
    "x26_unknown_rule_config_key.yml": (
        contract(
            "bad", [rule("required_layers", "required_layers", "{layers: [lines], strict: x}")]
        ).encode(),
        "unknown_field",
    ),
    "x30_boolean_scalar.yml": (
        contract(
            "bad", [rule("required_layers", "required_layers", "{layers: [lines], strict: true}")]
        ).encode(),
        "forbidden_yaml_tag",
    ),
    "x27_bad_contract_id.yml": (_OK.replace("uat-bad", "UAT_BAD").encode(), "invalid_contract_id"),
    "x28_missing_suggested_action.yml": (
        _OK.replace("    suggested_action: fix data.\n", "").encode(),
        "missing_required_field",
    ),
}


def build_contracts(out: Path, repo: Path) -> None:
    contracts = out / "contracts"
    contracts.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(
        repo / "tests/conformance/v1/contracts/reference.yml", contracts / "c00_reference.yml"
    )
    for name in (
        "endpoint_strict",
        "boundary_narrow",
        "boundary_wkt",
        "field_type_mismatch",
        "missing_column",
        "missing_layer_info",
        "missing_layer_warning",
        "missing_layer_critical",
    ):
        shutil.copyfile(
            repo / f"tests/conformance/v1/contracts/{name}.yml", contracts / f"c_{name}.yml"
        )
    for name, text in VALID_CONTRACTS.items():
        (contracts / name).write_text(text, encoding="utf-8")
    for name, (payload, _code) in INVALID_CONTRACTS.items():
        (contracts / name).write_bytes(payload)
    (contracts / "x29_empty_file.yml").write_bytes(b"")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    build_data(args.out, args.repo)
    build_contracts(args.out, args.repo)
    print(f"UAT package written to {args.out}")


if __name__ == "__main__":
    main()
