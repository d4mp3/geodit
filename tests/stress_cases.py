"""Generated workloads with independently counted logical sizes."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from itertools import chain
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import numpy as np
from numpy.typing import NDArray
from shapely import to_wkb
from shapely.geometry import LineString, Point

from support.contracts import contract, rule
from support.dataset_artifacts import Layer, geopackage, zip_archive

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
PER_ITEM_LIMITS = {
    "max_total_features": "max_features_per_layer",
    "max_total_coordinates": "max_coordinates_per_feature",
    "max_total_variable_width_bytes": "max_variable_width_value_bytes",
    "max_total_spatial_candidate_pairs": "max_spatial_candidate_pairs_per_rule",
}


@dataclass(frozen=True)
class Workload:
    package: bytes
    contract: bytes
    finding_count: int = 0


def _required(*layers: str) -> str:
    return rule("required", "required_layers", f"{{layers: [{', '.join(layers)}]}}")


def _layer(
    name: str,
    count: int,
    *,
    geometry: bytes | None = None,
    field_count: int = 1,
    text: str | None = None,
) -> Layer:
    values: NDArray[np.generic] = (
        np.full(count, text, dtype=object) if text is not None else np.arange(count, dtype=np.int64)
    )
    geometries = np.empty(count, dtype=object)
    geometries.fill(geometry)
    return Layer(name, {f"field_{index}": values for index in range(field_count)}, geometries)


def archive_workload(name: str, limit: int) -> Workload:
    with ZipFile(ROOT / "packages" / "baseline.zip") as source:
        originals = [(member.filename, source.read(member)) for member in source.infolist()]
    total = sum(len(data) for _, data in originals)
    members: list[tuple[ZipInfo | str, bytes | Iterable[bytes]]] = []
    for filename, data in originals:
        info = ZipInfo(filename, date_time=(2000, 1, 1, 0, 0, 0))
        info.compress_type = ZIP_DEFLATED
        content: Iterable[bytes] = (data,)
        # SHP's declared length excludes padding; extraction still counts every byte.
        if name == "max_expanded_archive_bytes" and filename == "lines.shp":
            assert limit >= total
            content = chain(content, _zeros(limit - total))
        members.append((info, content))
    if name == "max_archive_entries":
        members += [(ZipInfo(f"padding-{index}/"), b"") for index in range(limit - len(originals))]
    return Workload(zip_archive(members), contract(_required("lines", "points")))


def _zeros(count: int) -> Iterator[bytes]:
    while count:
        size = min(count, 1_048_576)
        yield b"\0" * size
        count -= size


def spatial_workload(path: Path, name: str, limit: int) -> Workload:
    # Equal point geometries make every target an exact nearest-distance tie.
    rule_count = 5 if name == "max_total_spatial_candidate_pairs" else 1
    endpoints = 2 if limit < 10_000 else 1_000
    targets = limit // (endpoints * rule_count)
    assert endpoints * targets * rule_count == limit
    line_layers = [f"lines_{index}" for index in range(rule_count)]
    package = geopackage(
        path,
        *(
            _layer(layer, endpoints // 2, geometry=to_wkb(LineString([(0, 0), (1, 0)])))
            for layer in line_layers
        ),
        _layer("targets", targets, geometry=to_wkb(Point(0, 1))),
        spatial_index=False,
    )
    rules = [_required(*line_layers, "targets")]
    for layer in (*line_layers, "targets"):
        for kind in ("crs_present", "crs_matches", "geometry_not_empty", "geometry_valid"):
            rules.append(rule(f"{layer}_{kind}", kind, f"{{layer: {layer}}}"))
    for index in range(rule_count):
        rules.append(
            rule(
                f"near_{index}",
                "endpoint_near_feature",
                f"{{line_layer: lines_{index}, target_layer: targets, max_distance_m: 2}}",
            )
        )
    return Workload(package, contract(*rules))


def generate_workload(directory: Path, name: str, limit: int) -> Workload:
    rules = [_required("lines")]
    findings = 0
    if name.startswith("max_archive") or name == "max_expanded_archive_bytes":
        return archive_workload(name, limit)
    if "spatial_candidate" in name:
        return spatial_workload(directory / "generated.gpkg", name, limit)
    if name == "max_source_bytes":
        source = (ROOT / "packages" / "baseline.gpkg").read_bytes()
        assert len(source) <= limit
        return Workload(
            source + b"\0" * (limit - len(source)), contract(_required("lines", "points"))
        )
    if name == "max_layers":
        layers = [_layer(f"layer_{index}", 1) for index in range(limit)]
        rules = [_required("layer_0")]
    elif name == "max_fields_per_layer":
        layers = [_layer("lines", 1, field_count=limit)]
    elif name in {"max_features_per_layer", "max_total_features"}:
        layer_count = 2 if name == "max_total_features" else 1
        layers = [_layer(f"layer_{index}", limit // layer_count) for index in range(layer_count)]
        rules = [_required("layer_0")]
    elif name in {"max_coordinates_per_feature", "max_total_coordinates"}:
        count = 40 if limit >= 10_000_000 else (8 if name == "max_total_coordinates" else 1)
        positions = limit // count
        assert positions * count == limit
        geometry = to_wkb(LineString(np.column_stack((np.arange(positions), np.zeros(positions)))))
        layers = [_layer("lines", count, geometry=geometry)]
    elif name in {"max_variable_width_value_bytes", "max_total_variable_width_bytes"}:
        count = (
            256 if limit >= 268_435_456 else (8 if name == "max_total_variable_width_bytes" else 1)
        )
        width = limit // count
        assert width * count == limit
        layers = [_layer("lines", count, text="a" * width)]
    elif name == "max_findings":
        layers = [_layer("lines", limit)]
        rules.append(rule("not_empty", "geometry_not_empty", "{layer: lines}"))
        findings = limit
    else:
        raise ValueError(f"Unknown workload: {name}")
    package = geopackage(directory / "generated.gpkg", *layers, spatial_index=False)
    return Workload(package, contract(*rules), findings)
