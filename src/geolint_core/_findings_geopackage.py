from __future__ import annotations

import os
import sqlite3
import stat
import struct
import tempfile
from collections.abc import Mapping
from contextlib import closing, suppress
from hashlib import sha256
from math import isfinite
from pathlib import Path
from typing import cast

from pyproj import CRS

from geolint_core._canonical_json import canonical_json_bytes, serialize_validation_result_json
from geolint_core._errors import ArtifactGenerationError
from geolint_core._validation_result import Finding, ValidationResult

_SCHEMA = """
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
CREATE TABLE validation_result (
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


def write_findings_geopackage(
    result: ValidationResult, destination: Path, *, replace: bool
) -> None:
    if not isinstance(result, ValidationResult):
        raise _failure("invalid_validation_result", "A completed Validation Result is required.")
    if not isinstance(destination, Path) or not isinstance(replace, bool):
        raise _failure("invalid_artifact_request", "The GeoPackage destination is invalid.")
    _check_destination(destination, replace=replace)

    try:
        crs_text = result.provenance.details["geometry_crs"]
        if not isinstance(crs_text, str) or not crs_text.startswith("EPSG:"):
            raise ValueError("invalid CRS")
        srs_id = int(crs_text.removeprefix("EPSG:"))
        if srs_id <= 0 or crs_text != f"EPSG:{srs_id}":
            raise ValueError("invalid CRS")
        crs = CRS.from_epsg(srs_id)
        canonical_result = serialize_validation_result_json(result)
        result_hash = f"sha256:{sha256(canonical_result).hexdigest()}"
    except Exception as error:
        raise _failure(
            "invalid_result_value", "The Validation Result cannot be projected."
        ) from error

    staged_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix=f".{destination.name}.", suffix=".gpkg", dir=destination.parent, delete=False
        ) as staged:
            staged_path = Path(staged.name)
        with closing(sqlite3.connect(staged_path)) as database, database:
            database.execute("PRAGMA application_id = 1196437808")
            database.execute("PRAGMA user_version = 10300")
            database.execute("PRAGMA foreign_keys = ON")
            database.executescript(_SCHEMA)
            _insert_metadata(database, result, crs, srs_id, result_hash)
            for position, finding in enumerate(result.findings, 1):
                _insert_finding(database, position, finding, srs_id)
        with closing(sqlite3.connect(f"{staged_path.as_uri()}?mode=ro", uri=True)) as database:
            if database.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise ValueError("SQLite integrity failure")
            if database.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ValueError("GeoPackage foreign key failure")
            if database.execute("SELECT count(*) FROM findings").fetchone() != (
                len(result.findings),
            ):
                raise ValueError("GeoPackage Finding count mismatch")
        _check_destination(destination, replace=replace)
        if replace:
            os.replace(staged_path, destination)
        else:
            # A hard link makes no-replace publication atomic even if another writer races us.
            os.link(staged_path, destination)
    except Exception as error:
        raise _failure(
            "findings_geopackage_failed", "The Findings GeoPackage could not be created."
        ) from error
    finally:
        if staged_path is not None:
            with suppress(OSError):
                staged_path.unlink(missing_ok=True)


def _check_destination(destination: Path, *, replace: bool) -> None:
    try:
        if not destination.parent.is_dir():
            raise _failure("invalid_artifact_destination", "The GeoPackage destination is unsafe.")
        try:
            target = destination.lstat()
        except FileNotFoundError:
            return
        if not stat.S_ISREG(target.st_mode):
            raise _failure("invalid_artifact_destination", "The GeoPackage destination is unsafe.")
        if not replace:
            raise _failure("artifact_exists", "The GeoPackage destination already exists.")
    except OSError as error:
        raise _failure(
            "invalid_artifact_destination", "The GeoPackage destination is unsafe."
        ) from error


def _insert_metadata(
    database: sqlite3.Connection,
    result: ValidationResult,
    crs: CRS,
    srs_id: int,
    result_hash: str,
) -> None:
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
    provenance = result.provenance
    details = provenance.details
    database.execute(
        "INSERT INTO validation_result VALUES (1, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            result.result_schema_version,
            result.verdict.value,
            result_hash,
            provenance.delivery_package_sha256,
            provenance.validation_contract_sha256,
            details["validation_contract_id"],
            details["validation_contract_version"],
            provenance.compatibility_fingerprint,
            canonical_json_bytes(
                {
                    "delivery_package_sha256": provenance.delivery_package_sha256,
                    "validation_contract_sha256": provenance.validation_contract_sha256,
                    "engine_name": provenance.engine_name,
                    "engine_version": provenance.engine_version,
                    "engine_build_sha256": provenance.engine_build_sha256,
                    "compatibility_manifest": provenance.compatibility_manifest,
                    "compatibility_fingerprint": provenance.compatibility_fingerprint,
                    "details": provenance.details,
                }
            ).decode("utf-8"),
        ),
    )


def _insert_finding(
    database: sqlite3.Connection, position: int, finding: Finding, srs_id: int
) -> None:
    target = finding.target
    feature_ref = target.get("feature_ref")
    feature_index = cast(int, feature_ref["index"]) if isinstance(feature_ref, Mapping) else None
    geometry = finding.diagnostic_geometry
    blob = None
    if geometry is not None:
        if geometry.get("type") != "Point":
            raise ValueError("unsupported diagnostic geometry")
        coordinates = geometry.get("coordinates")
        if not isinstance(coordinates, tuple) or len(coordinates) != 2:
            raise ValueError("invalid diagnostic coordinates")
        x, y = coordinates
        if not all(isinstance(value, int | float) and isfinite(value) for value in (x, y)):
            raise ValueError("invalid diagnostic coordinates")
        blob = b"GP\x00\x01" + struct.pack("<i", srs_id) + struct.pack("<BIdd", 1, 1, x, y)
    database.execute(
        "INSERT INTO findings VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            position,
            finding.finding_id,
            finding.rule_id,
            finding.severity.value,
            finding.message,
            finding.suggested_action,
            target["kind"],
            target.get("layer"),
            target.get("field"),
            feature_index,
            canonical_json_bytes(target).decode("utf-8"),
            canonical_json_bytes(finding.details).decode("utf-8"),
            blob,
        ),
    )


def _failure(code: str, message: str) -> ArtifactGenerationError:
    return ArtifactGenerationError(code, message, artifact_kind="findings_geopackage")
