"""Independent, read-only logical inspection of a Findings GeoPackage."""

from __future__ import annotations

import sqlite3
import struct
from contextlib import closing
from pathlib import Path
from re import finditer, sub
from typing import Any


def inspect_findings(path: Path) -> dict[str, Any]:
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as database:
        database.execute("PRAGMA foreign_keys = ON")
        table_names = sorted(
            row[0]
            for row in database.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        )
        columns = {
            name: [tuple(row[1:6]) for row in database.execute(f'PRAGMA table_info("{name}")')]
            for name in table_names
        }
        constraints = {}
        for name in table_names:
            definition = database.execute(
                "SELECT sql FROM sqlite_master WHERE name = ?", (name,)
            ).fetchone()[0]
            foreign_keys = sorted(
                [list(row[2:]) for row in database.execute(f'PRAGMA foreign_key_list("{name}")')]
            )
            unique_columns = sorted(
                [column[2] for column in database.execute(f'PRAGMA index_info("{index[1]}")')]
                for index in database.execute(f'PRAGMA index_list("{name}")')
                if index[2] and index[3] != "pk"
            )
            constraints[name] = {
                "checks": _checks(definition),
                "foreign_keys": foreign_keys,
                "unique_columns": unique_columns,
            }
        contents = list(
            database.execute(
                "SELECT table_name, data_type, identifier, description, last_change, srs_id "
                "FROM gpkg_contents ORDER BY table_name"
            )
        )
        crs = list(
            database.execute(
                "SELECT srs_id, organization, organization_coordsys_id, definition "
                "FROM gpkg_spatial_ref_sys ORDER BY srs_id"
            )
        )
        geometry_columns = list(
            database.execute(
                "SELECT table_name, column_name, geometry_type_name, srs_id, z, m "
                "FROM gpkg_geometry_columns"
            )
        )
        result = database.execute("SELECT * FROM validation_result").fetchall()
        rows = [
            (*row[:-1], _point(row[-1]))
            for row in database.execute("SELECT * FROM findings ORDER BY fid")
        ]
        return {
            "application_id": database.execute("PRAGMA application_id").fetchone()[0],
            "user_version": database.execute("PRAGMA user_version").fetchone()[0],
            "integrity": database.execute("PRAGMA integrity_check").fetchone()[0],
            "foreign_key_errors": list(database.execute("PRAGMA foreign_key_check")),
            "table_names": table_names,
            "columns": columns,
            "constraints": constraints,
            "contents": contents,
            "crs": crs,
            "geometry_columns": geometry_columns,
            "result": result,
            "rows": rows,
        }


def _point(blob: bytes | None) -> tuple[int, float, float] | None:
    if blob is None:
        return None
    assert len(blob) == 29
    assert blob[:4] == b"GP\x00\x01"
    srs_id = struct.unpack_from("<i", blob, 4)[0]
    byte_order, geometry_type, x, y = struct.unpack_from("<BIdd", blob, 8)
    assert (byte_order, geometry_type) == (1, 1)
    return srs_id, x, y


def _checks(definition: str) -> list[str]:
    expressions = []
    for match in finditer(r"\bCHECK\s*\(", definition):
        depth = 1
        for position in range(match.end(), len(definition)):
            if definition[position] == "(":
                depth += 1
            elif definition[position] == ")":
                depth -= 1
                if depth == 0:
                    expression = definition[match.end() : position]
                    expressions.append(sub(r"\s*([=(),])\s*", r"\1", expression.strip()))
                    break
    return sorted(expressions)
