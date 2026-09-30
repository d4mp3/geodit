"""Generated workloads with independently counted logical sizes."""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import numpy as np
import pyogrio.raw
from numpy.typing import NDArray
from shapely import to_wkb
from shapely.geometry import LineString, Point

ROOT = Path(__file__).parent / "conformance" / "v1"
COMPACT_LIMITS = {
    "max_source_bytes": 131_072,
    "max_archive_entries": 16,
    "max_expanded_archive_bytes": 65_536,
    "max_layers": 4,
    "max_fields_per_layer": 8,
    "max_features_per_layer": 40,
    "max_total_features": 80,
    "max_coordinates_per_feature": 50,
    "max_total_coordinates": 400,
    "max_variable_width_value_bytes": 1_024,
    "max_total_variable_width_bytes": 8_192,
    "max_findings": 40,
    "max_spatial_candidate_pairs_per_rule": 256,
    "max_total_spatial_candidate_pairs": 640,
}


@dataclass(frozen=True)
class Workload:
    package: bytes
    contract: bytes
    finding_count: int = 0


def contract(rules: str) -> bytes:
    return (
        "schema_version: 1\ncontract_id: scheduled-stress\ncontract_version: 1.0.0\n"
        "expected_crs: EPSG:2180\nrules:\n" + rules
    ).encode()


def rule(rule_id: str, kind: str, config: str) -> str:
    return (
        f"  - rule_id: {rule_id}\n    type: {kind}\n    severity: error\n"
        f"    suggested_action: Correct the delivery.\n    config: {{{config}}}\n"
    )


def required(*layers: str) -> str:
    return rule("required", "required_layers", f"layers: [{', '.join(layers)}]")


def write_layer(
    path: Path,
    name: str,
    count: int,
    *,
    geometry: bytes | None = None,
    field_count: int = 1,
    text: str | None = None,
) -> None:
    values: NDArray[np.generic] = (
        np.full(count, text, dtype=object) if text is not None else np.arange(count, dtype=np.int64)
    )
    geometries = np.empty(count, dtype=object)
    geometries.fill(geometry)
    pyogrio.raw.write(
        path,
        geometries,
        [values] * field_count,
        [f"field_{index}" for index in range(field_count)],
        layer=name,
        driver="GPKG",
        geometry_type="Unknown",
        crs="EPSG:2180",
        append=path.exists(),
        layer_options={"SPATIAL_INDEX": "NO"},
    )


def archive_workload(name: str, limit: int) -> Workload:
    buffer = BytesIO()
    with ZipFile(ROOT / "packages" / "baseline.zip") as source:
        members = source.infolist()
        total = sum(member.file_size for member in members)
        with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as destination:
            for member in members:
                info = ZipInfo(member.filename, date_time=(2000, 1, 1, 0, 0, 0))
                info.compress_type = ZIP_DEFLATED
                with destination.open(info, "w") as stream:
                    stream.write(source.read(member))
                    # SHP's declared length excludes padding; extraction still counts every byte.
                    if name == "max_expanded_archive_bytes" and member.filename == "lines.shp":
                        remaining = limit - total
                        assert remaining >= 0
                        while remaining:
                            size = min(remaining, 1_048_576)
                            stream.write(b"\0" * size)
                            remaining -= size
            if name == "max_archive_entries":
                for index in range(limit - len(members)):
                    destination.writestr(ZipInfo(f"padding-{index}/"), b"")
    return Workload(buffer.getvalue(), contract(required("lines", "points")))


def spatial_workload(path: Path, name: str, limit: int) -> Workload:
    # Equal point geometries make every target an exact nearest-distance tie.
    rule_count = 5 if name == "max_total_spatial_candidate_pairs" else 1
    endpoints = 2 if limit < 10_000 else 1_000
    targets = limit // (endpoints * rule_count)
    assert endpoints * targets * rule_count == limit
    line_layers = [f"lines_{index}" for index in range(rule_count)]
    for layer in line_layers:
        write_layer(path, layer, endpoints // 2, geometry=to_wkb(LineString([(0, 0), (1, 0)])))
    write_layer(path, "targets", targets, geometry=to_wkb(Point(0, 1)))
    rules = required(*line_layers, "targets")
    for layer in (*line_layers, "targets"):
        for kind in ("crs_present", "crs_matches", "geometry_not_empty", "geometry_valid"):
            rules += rule(f"{layer}_{kind}", kind, f"layer: {layer}")
    for index in range(rule_count):
        rules += rule(
            f"near_{index}",
            "endpoint_near_feature",
            f"line_layer: lines_{index}, target_layer: targets, max_distance_m: 2",
        )
    return Workload(path.read_bytes(), contract(rules))


def generate_workload(directory: Path, name: str, limit: int) -> Workload:
    path = directory / "generated.gpkg"
    rules = required("lines")
    findings = 0
    if name.startswith("max_archive") or name == "max_expanded_archive_bytes":
        return archive_workload(name, limit)
    if "spatial_candidate" in name:
        return spatial_workload(path, name, limit)
    if name == "max_source_bytes":
        source = (ROOT / "packages" / "baseline.gpkg").read_bytes()
        assert len(source) <= limit
        return Workload(
            source + b"\0" * (limit - len(source)), contract(required("lines", "points"))
        )
    if name == "max_layers":
        for index in range(limit):
            write_layer(path, f"layer_{index}", 1)
        rules = required("layer_0")
    elif name == "max_fields_per_layer":
        write_layer(path, "lines", 1, field_count=limit)
    elif name in {"max_features_per_layer", "max_total_features"}:
        layer_count = 2 if name == "max_total_features" else 1
        for index in range(layer_count):
            write_layer(path, f"layer_{index}", limit // layer_count)
        rules = required("layer_0")
    elif name in {"max_coordinates_per_feature", "max_total_coordinates"}:
        count = 40 if limit >= 10_000_000 else (8 if name == "max_total_coordinates" else 1)
        positions = limit // count
        assert positions * count == limit
        geometry = to_wkb(LineString(np.column_stack((np.arange(positions), np.zeros(positions)))))
        write_layer(path, "lines", count, geometry=geometry)
    elif name in {"max_variable_width_value_bytes", "max_total_variable_width_bytes"}:
        count = (
            256 if limit >= 268_435_456 else (8 if name == "max_total_variable_width_bytes" else 1)
        )
        width = limit // count
        assert width * count == limit
        write_layer(path, "lines", count, text="a" * width)
    elif name == "max_findings":
        write_layer(path, "lines", limit)
        rules += rule("not_empty", "geometry_not_empty", "layer: lines")
        findings = limit
    else:
        raise ValueError(f"Unknown workload: {name}")
    return Workload(path.read_bytes(), contract(rules), findings)
