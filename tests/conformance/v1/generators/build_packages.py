"""Rebuild the reviewed, small Phase 01 Delivery Package inputs."""

from __future__ import annotations

import argparse
import sqlite3
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import numpy as np
import pyogrio.raw
from shapely import to_wkb
from shapely.geometry import LineString, Point, Polygon

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_DIR = ROOT / "packages"


def _geometries(layer: str, variant: str) -> list[LineString | Point | Polygon | None]:
    if layer == "lines":
        geometries: list[LineString | Point | Polygon | None] = [
            LineString([(0, 0), (10, 0)]),
            LineString([(0, 10), (10, 10)]),
        ]
        if variant == "null_line":
            geometries[1] = None
        elif variant == "invalid_line":
            geometries[1] = Polygon([(0, 0), (10, 10), (10, 0), (0, 10), (0, 0)])
        return geometries
    return [Point(0, 1), Point(10, 1), Point(0, 9), Point(10, 9)]


def _write_layer(path: Path, layer: str, variant: str, driver: str) -> None:
    geometries = _geometries(layer, variant)
    field = "line_id" if layer == "lines" else "point_id"
    values = (
        ["A", "A" if variant == "duplicate_id" else "B"]
        if layer == "lines"
        else ["P1", "P2", "P3", "P4"]
    )
    pyogrio.raw.write(
        path,
        np.asarray(
            [to_wkb(geometry) if geometry is not None else None for geometry in geometries],
            dtype=object,
        ),
        [np.asarray(values, dtype=object)],
        [field],
        layer=layer if driver == "GPKG" else None,
        driver=driver,
        geometry_type="Unknown"
        if variant in {"null_line", "invalid_line"} and layer == "lines"
        else ("LineString" if layer == "lines" else "Point"),
        crs="EPSG:4326" if variant == "mismatched_crs" and layer == "lines" else "EPSG:2180",
        append=driver == "GPKG" and path.exists(),
        layer_options={"SPATIAL_INDEX": "NO"} if driver == "GPKG" else None,
    )


def _gpkg(variant: str, directory: Path) -> bytes:
    path = directory / "source.gpkg"
    for layer in ("lines", "points"):
        _write_layer(path, layer, variant, "GPKG")
    with sqlite3.connect(path) as database:
        database.execute("UPDATE gpkg_contents SET last_change = '2000-01-01T00:00:00.000Z'")
        database.commit()
        database.execute("VACUUM")
    data = bytearray(path.read_bytes())
    # GDAL may commit metadata once more depending on connection close order.
    # Both SQLite header counters describe the same final database state.
    data[24:28] = (1).to_bytes(4, "big")
    data[92:96] = (1).to_bytes(4, "big")
    # Preserve the reviewed producer metadata across Python SQLite patch versions.
    data[96:100] = (3053002).to_bytes(4, "big")
    return bytes(data)


def _zip(directory: Path, *, omit_line_crs: bool = False) -> bytes:
    buffer = BytesIO()
    for layer in ("lines", "points"):
        _write_layer(directory / f"{layer}.shp", layer, "baseline", "ESRI Shapefile")
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        for path in sorted(directory.iterdir()):
            if path.suffix.lower() not in {".shp", ".shx", ".dbf", ".prj", ".cpg"}:
                continue
            if omit_line_crs and path.name == "lines.prj":
                continue
            member = ZipInfo(path.name, date_time=(2000, 1, 1, 0, 0, 0))
            member.compress_type = ZIP_DEFLATED
            member.external_attr = 0o100644 << 16
            data = bytearray(path.read_bytes())
            if path.suffix.lower() == ".dbf":
                # DBF's update date is wall-clock metadata, not a source attribute.
                # Keep the reviewed 2026-09-29 date (year since 1900, month, day).
                data[1:4] = bytes((126, 9, 29))
            archive.writestr(member, data)
    return buffer.getvalue()


def _rewrite_zip(source: bytes, *, omitted: str | None = None, unsafe: bool = False) -> bytes:
    buffer = BytesIO()
    with (
        ZipFile(BytesIO(source)) as original,
        ZipFile(buffer, "w", compression=ZIP_DEFLATED) as output,
    ):
        for name in sorted(original.namelist()):
            if name == omitted:
                continue
            member_name = "../lines.shp" if unsafe and name == "lines.shp" else name
            member = ZipInfo(member_name, date_time=(2000, 1, 1, 0, 0, 0))
            member.compress_type = ZIP_DEFLATED
            member.external_attr = 0o100644 << 16
            output.writestr(member, original.read(name))
    return buffer.getvalue()


def build_packages() -> dict[str, bytes]:
    packages = {}
    for name in ("baseline", "duplicate_id", "null_line", "invalid_line", "mismatched_crs"):
        with TemporaryDirectory() as temporary:
            packages[f"{name}.gpkg"] = _gpkg(name, Path(temporary))
    with TemporaryDirectory() as temporary:
        packages["baseline.zip"] = _zip(Path(temporary))
    with TemporaryDirectory() as temporary:
        packages["missing_line_crs.zip"] = _zip(Path(temporary), omit_line_crs=True)
    packages["incomplete.zip"] = _rewrite_zip(packages["baseline.zip"], omitted="lines.shx")
    packages["unsafe.zip"] = _rewrite_zip(packages["baseline.zip"], unsafe=True)
    packages["unsupported.bin"] = b"not a spatial data package\n"
    packages["malformed.gpkg"] = packages["baseline.gpkg"][:128]
    return packages


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    PACKAGE_DIR.mkdir(parents=True, exist_ok=True)
    for name, data in build_packages().items():
        path = PACKAGE_DIR / name
        if args.check:
            if path.read_bytes() != data:
                raise SystemExit(f"Package differs from reviewed fixture: {name}")
        else:
            path.write_bytes(data)


if __name__ == "__main__":
    main()
