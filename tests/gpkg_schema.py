"""GeoPackage schema-extension edits that pyogrio cannot write itself."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path


def declare_json_column(path: Path, layer: str, column: str) -> None:
    # GDAL reports a text column as OFTString/OFSTJSON only when the gpkg_schema
    # extension registers it with the application/json MIME type.
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS gpkg_data_columns ("
            "table_name TEXT NOT NULL, column_name TEXT NOT NULL, name TEXT, title TEXT, "
            "description TEXT, mime_type TEXT, constraint_name TEXT, "
            "CONSTRAINT pk_gdc PRIMARY KEY (table_name, column_name))"
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS gpkg_extensions ("
            "table_name TEXT, column_name TEXT, extension_name TEXT NOT NULL, "
            "definition TEXT NOT NULL, scope TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO gpkg_extensions VALUES (?, NULL, ?, ?, ?)",
            (
                "gpkg_data_columns",
                "gpkg_schema",
                "http://www.geopackage.org/spec/#extension_schema",
                "read-write",
            ),
        )
        connection.execute(
            "INSERT INTO gpkg_data_columns (table_name, column_name, mime_type) VALUES (?, ?, ?)",
            (layer, column, "application/json"),
        )
