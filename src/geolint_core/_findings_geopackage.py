from __future__ import annotations

import sqlite3
import struct
from contextlib import closing
from pathlib import Path

from pyproj import CRS

from geolint_core._errors import ArtifactGenerationError
from geolint_core._result_schema import FINDINGS_TABLES, _FindingRow, _FindingsGeoPackageRows

_GEOPACKAGE_TABLES = """
CREATE TABLE gpkg_spatial_ref_sys (
    srs_name TEXT NOT NULL, srs_id INTEGER NOT NULL PRIMARY KEY,
    organization TEXT NOT NULL, organization_coordsys_id INTEGER NOT NULL,
    definition TEXT NOT NULL, description TEXT
);
CREATE TABLE gpkg_contents (
    table_name TEXT NOT NULL PRIMARY KEY, data_type TEXT NOT NULL,
    identifier TEXT UNIQUE, description TEXT DEFAULT '', last_change DATETIME NOT NULL
        DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    min_x DOUBLE, min_y DOUBLE, max_x DOUBLE, max_y DOUBLE,
    srs_id INTEGER REFERENCES gpkg_spatial_ref_sys(srs_id)
);
CREATE TABLE gpkg_geometry_columns (
    table_name TEXT NOT NULL, column_name TEXT NOT NULL,
    geometry_type_name TEXT NOT NULL, srs_id INTEGER NOT NULL,
    z TINYINT NOT NULL, m TINYINT NOT NULL,
    PRIMARY KEY (table_name, column_name),
    FOREIGN KEY (srs_id) REFERENCES gpkg_spatial_ref_sys(srs_id),
    FOREIGN KEY (table_name) REFERENCES gpkg_contents(table_name)
);
"""


def write_findings_geopackage(rows: _FindingsGeoPackageRows, path: Path) -> None:
    """Write projected Findings GeoPackage rows into the empty staged file at `path`."""

    try:
        crs_text = rows.geometry_crs
        if not crs_text.startswith("EPSG:"):
            raise ValueError("invalid CRS")
        srs_id = int(crs_text.removeprefix("EPSG:"))
        if srs_id <= 0 or crs_text != f"EPSG:{srs_id}":
            raise ValueError("invalid CRS")
        crs = CRS.from_epsg(srs_id)
    except Exception as error:
        raise ArtifactGenerationError(
            "invalid_result_value",
            "The Validation Result cannot be projected.",
            artifact_kind="findings_geopackage",
        ) from error

    with closing(sqlite3.connect(path)) as database, database:
        database.execute("PRAGMA application_id = 1196437808")
        database.execute("PRAGMA user_version = 10300")
        database.execute("PRAGMA foreign_keys = ON")
        database.executescript(_GEOPACKAGE_TABLES + FINDINGS_TABLES)
        _register_tables(database, crs, srs_id)
        database.execute(
            f"INSERT INTO validation_result VALUES ({_placeholders(len(rows.result_row))})",
            rows.result_row,
        )
        for position, row in enumerate(rows.finding_rows, 1):
            _insert_finding(database, position, row, srs_id)


def verify_findings_geopackage(path: Path, finding_count: int) -> None:
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as database:
        if database.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("SQLite integrity failure")
        if database.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise ValueError("GeoPackage foreign key failure")
        if database.execute("SELECT count(*) FROM findings").fetchone() != (finding_count,):
            raise ValueError("GeoPackage Finding count mismatch")


def _register_tables(database: sqlite3.Connection, crs: CRS, srs_id: int) -> None:
    database.executemany(
        "INSERT INTO gpkg_spatial_ref_sys VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("Undefined Cartesian SRS", -1, "NONE", -1, "undefined", "undefined Cartesian"),
            ("Undefined geographic SRS", 0, "NONE", 0, "undefined", "undefined geographic"),
            ("WGS 84 geodetic", 4326, "EPSG", 4326, CRS.from_epsg(4326).to_wkt(), ""),
            *([(crs.name, srs_id, "EPSG", srs_id, crs.to_wkt(), "")] if srs_id != 4326 else []),
        ],
    )
    database.executemany(
        "INSERT INTO gpkg_contents (table_name, data_type, identifier, description, "
        "last_change, srs_id) VALUES (?, ?, ?, ?, '2000-01-01T00:00:00.000Z', ?)",
        [
            ("validation_result", "attributes", "validation_result", "Result provenance", None),
            ("findings", "features", "findings", "Validation findings", srs_id),
        ],
    )
    database.execute(
        "INSERT INTO gpkg_geometry_columns VALUES ('findings', 'geom', 'POINT', ?, 0, 0)",
        (srs_id,),
    )


def _insert_finding(
    database: sqlite3.Connection, position: int, row: _FindingRow, srs_id: int
) -> None:
    point = row.point
    blob = None
    if point is not None:
        blob = (
            b"GP\x00\x01" + struct.pack("<i", srs_id) + struct.pack("<BIdd", 1, 1, point.x, point.y)
        )
    values = (position, *row.columns, blob)
    database.execute(f"INSERT INTO findings VALUES ({_placeholders(len(values))})", values)


def _placeholders(count: int) -> str:
    return ", ".join("?" * count)
