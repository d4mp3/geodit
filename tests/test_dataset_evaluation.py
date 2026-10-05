from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

import numpy as np
import pyogrio.raw
import pytest
from shapely import LineString, Point, Polygon
from shapely.geometry.base import BaseGeometry

from geolint_core import RuleOutcomeStatus, TechnicalFailure, Verdict
from geolint_core._dataset import (
    _Dataset,
    _FieldValue,
    _Layer,
    _LogicalType,
    _SourceType,
    _UnreadableValue,
    build_dataset,
    build_field,
    build_geometry_column,
    build_layer,
)
from support.contracts import contract, rule
from support.dataset_artifacts import FieldValues, Layer, declare_json_column, geopackage
from support.validation import evaluate, validate


@dataclass(frozen=True)
class _Column:
    """One field as written to a GeoPackage and as the GeoPackage adapter reads it back."""

    name: str
    logical_type: _LogicalType
    source_type: tuple[str, str]
    values: Sequence[_FieldValue | None]
    written: FieldValues | None = None
    json: bool = False


@dataclass(frozen=True)
class _LayerCase:
    name: str
    columns: tuple[_Column, ...] = ()
    geometries: Sequence[BaseGeometry | None] | None = None
    geometry_type: str = "Unknown"
    crs: str | None = "EPSG:2180"
    # GDAL writes Python bytes as text, so binary values are stored through SQLite.
    binary: tuple[bytes | None, ...] = ()

    def built(self) -> _Layer:
        fields = [
            build_field(
                column.name,
                column.logical_type,
                column.values,
                source_type=_SourceType(*column.source_type),
            )
            for column in self.columns
        ]
        if self.binary:
            fields.append(
                build_field(
                    "binary_value",
                    _LogicalType.BINARY,
                    self.binary,
                    source_type=_SourceType("OFTBinary", "OFSTNone"),
                )
            )
        return build_layer(
            self.name,
            fields=fields,
            geometry=(
                None
                if self.geometries is None
                else build_geometry_column(self.geometries, crs=self.crs)
            ),
        )

    def written(self) -> Layer:
        return Layer(
            self.name,
            {
                column.name: column.values if column.written is None else column.written
                for column in self.columns
            },
            geometries=self.geometries,
            geometry_type=self.geometry_type,
            crs=self.crs,
        )


def _geopackage_and_dataset(tmp_path: Path, *layers: _LayerCase) -> tuple[bytes, _Dataset]:
    """A GeoPackage and the in-memory Dataset its adapter should read from it."""

    path = tmp_path / "dataset.gpkg"
    # Without the R-tree, SQLite can update a table that has a geometry column.
    geopackage(path, *(layer.written() for layer in layers), spatial_index=False)
    for layer in layers:
        for column in layer.columns:
            if column.json:
                declare_json_column(path, layer.name, column.name)
        if layer.binary:
            with closing(sqlite3.connect(path)) as connection, connection:
                connection.execute(f'ALTER TABLE "{layer.name}" ADD COLUMN "binary_value" BLOB')
                connection.executemany(
                    f'UPDATE "{layer.name}" SET "binary_value" = ? WHERE "fid" = ?',
                    [(value, fid) for fid, value in enumerate(layer.binary, start=1)],
                )
    package = path.read_bytes()
    return package, build_dataset(
        *(layer.built() for layer in layers),
        format="geopackage",
        content_sha256=f"sha256:{sha256(package).hexdigest()}",
    )


_POINTS = _LayerCase(
    "points",
    (_Column("point_id", _LogicalType.INTEGER, ("OFTInteger64", "OFSTNone"), [1, 2, 3]),),
    geometries=[Point(0, 0), Point(5, 5), Point(20, 20)],
    geometry_type="Point",
)
_LINES = _LayerCase(
    "lines",
    (
        _Column(
            "line_id",
            _LogicalType.STRING,
            ("OFTString", "OFSTNone"),
            ["a", "b", "a", None, "c", "d"],
        ),
    ),
    geometries=[
        LineString([(0, 0), (5, 5)]),
        None,
        LineString(),
        LineString([(1, 1), (1, 1)]),
        LineString([(5, 5), (15, 15)]),
        # Inside the Boundary BBOX but across its notch, and far from every point.
        LineString([(0.5, 3), (0.5, 7)]),
    ],
    geometry_type="LineString",
)
_AREAS = _LayerCase(
    "areas",
    geometries=[Polygon([(0, 0), (2, 2), (2, 0), (0, 2)]), Polygon()],
    geometry_type="Polygon",
)
_UNLOCATED = _LayerCase(
    "unlocated",
    geometries=[Point(1, 1)],
    geometry_type="Point",
    crs=None,
)
_FLOAT32 = (float(np.float32(0.1)), float(np.float32(0.2)), float(np.float32(0.1)))
_RECORDS = _LayerCase(
    "records",
    (
        _Column(
            "boolean_value", _LogicalType.BOOLEAN, ("OFTInteger", "OFSTBoolean"), [True, None, True]
        ),
        _Column("integer_value", _LogicalType.INTEGER, ("OFTInteger64", "OFSTNone"), [7, None, 7]),
        _Column(
            "integer_16_value",
            _LogicalType.INTEGER,
            ("OFTInteger", "OFSTInt16"),
            [1, 2, 1],
            written=np.asarray([1, 2, 1], dtype=np.int16),
        ),
        _Column(
            "real_value",
            _LogicalType.REAL,
            ("OFTReal", "OFSTNone"),
            [0.5, None, None],
            written=[0.5, None, float("nan")],
        ),
        _Column(
            "real_32_value",
            _LogicalType.REAL,
            ("OFTReal", "OFSTFloat32"),
            _FLOAT32,
            written=np.asarray([0.1, 0.2, 0.1], dtype=np.float32),
        ),
        _Column("string_value", _LogicalType.STRING, ("OFTString", "OFSTNone"), ["x", "x", None]),
        _Column(
            "json_value",
            _LogicalType.JSON,
            ("OFTString", "OFSTJSON"),
            ['{"a":1}', None, '{"a":1}'],
            json=True,
        ),
        _Column(
            "date_value",
            _LogicalType.DATE,
            ("OFTDate", "OFSTNone"),
            ["2026-01-02", None, "2026-01-02"],
            written=np.ma.masked_array(
                np.asarray(["2026-01-02", "2026-01-02", "2026-01-02"], dtype="datetime64[D]"),
                mask=[False, True, False],
            ),
        ),
        _Column(
            "datetime_value",
            _LogicalType.DATETIME,
            ("OFTDateTime", "OFSTNone"),
            ["2026-01-02T03:04:05.123", None, "2026-01-02T03:04:05.123"],
            written=np.asarray(
                ["2026-01-02T03:04:05.123", "NaT", "2026-01-02T03:04:05.123"],
                dtype="datetime64[ms]",
            ),
        ),
    ),
    binary=(b"\x00\xff", None, b"\x00\xff"),
)
_EMPTY = _LayerCase("empty", geometries=[], geometry_type="Point")


def _every_rule_type() -> bytes:
    unique = [
        rule(
            f"{name}_unique",
            "unique_values",
            f"{{layer: records, field: {name}, null_policy: {policy}}}",
        )
        for name, policy in (
            ("boolean_value", "reject"),
            ("integer_value", "ignore"),
            ("integer_16_value", "reject"),
            ("real_value", "reject"),
            ("real_32_value", "ignore"),
            ("string_value", "reject"),
            ("json_value", "ignore"),
            ("date_value", "reject"),
            ("datetime_value", "ignore"),
            ("binary_value", "reject"),
        )
    ]
    field_types = [
        rule(
            f"{name}_type",
            "field_types",
            f"{{layer: records, field: {name}, expected_type: {expected}}}",
        )
        for name, expected in (
            ("boolean_value", "boolean"),
            ("integer_value", "integer"),
            ("integer_16_value", "integer"),
            ("real_value", "real"),
            ("real_32_value", "integer"),
            ("string_value", "string"),
            ("json_value", "string"),
            ("date_value", "date"),
            ("datetime_value", "date"),
            ("binary_value", "binary"),
        )
    ]
    geometry = [
        rule(f"{layer}_{rule_type}", rule_type, f"{{layer: {layer}}}")
        for layer in ("lines", "points", "areas", "unlocated", "empty")
        for rule_type in (
            "geometry_valid",
            "geometry_not_empty",
            "crs_present",
            "crs_matches",
            "coordinate_range",
            "within_boundary",
        )
    ]
    return contract(
        rule(
            "layers_required",
            "required_layers",
            "{layers: [points, lines, areas, unlocated, records, empty, absent]}",
        ),
        rule("line_columns", "required_columns", "{layer: lines, columns: [line_id, kind]}"),
        rule("absent_columns", "required_columns", "{layer: absent, columns: [code]}"),
        rule(
            "record_columns",
            "required_columns",
            "{layer: records, columns: ["
            + ", ".join(column.name for column in _RECORDS.columns)
            + ", binary_value]}",
        ),
        rule("kind_type", "field_types", "{layer: lines, field: kind, expected_type: string}"),
        rule(
            "line_ids_unique",
            "unique_values",
            "{layer: lines, field: line_id, null_policy: reject}",
        ),
        rule(
            "endpoints_near_points",
            "endpoint_near_feature",
            "{line_layer: lines, target_layer: points, max_distance_m: 1}",
        ),
        *unique,
        *field_types,
        *geometry,
        boundary="{wkt: 'POLYGON ((0 0, 10 0, 10 10, 0 10, 0 6, 2 5, 0 4, 0 0))'}",
    )


def test_an_in_memory_dataset_evaluates_to_the_result_of_its_geopackage(
    tmp_path: Path,
) -> None:
    package, dataset = _geopackage_and_dataset(
        tmp_path, _POINTS, _LINES, _AREAS, _UNLOCATED, _RECORDS, _EMPTY
    )
    contract_bytes = _every_rule_type()

    result = evaluate(dataset, contract_bytes)

    # The case only proves parity if every kind of Rule Outcome actually occurs.
    assert result.verdict is Verdict.FAIL
    assert {outcome.status for outcome in result.rule_outcomes} == set(RuleOutcomeStatus)
    assert {finding.rule_id for finding in result.findings} >= {
        "line_columns",
        "line_ids_unique",
        "real_32_value_type",
        "lines_geometry_valid",
        "areas_geometry_not_empty",
        "unlocated_crs_present",
        "lines_within_boundary",
        "endpoints_near_points",
        "binary_value_unique",
    }
    assert result == validate(package, contract_bytes)


@pytest.mark.parametrize(
    "layers",
    [
        pytest.param((_RECORDS,), id="attribute table only"),
        pytest.param((_UNLOCATED, _EMPTY), id="missing CRS and no features"),
    ],
)
def test_smaller_in_memory_datasets_evaluate_to_the_results_of_their_geopackages(
    tmp_path: Path, layers: tuple[_LayerCase, ...]
) -> None:
    package, dataset = _geopackage_and_dataset(tmp_path, *layers)
    contract_bytes = contract(
        rule(
            "layers_required",
            "required_layers",
            "{layers: [" + ", ".join(layer.name for layer in layers) + ", lines]}",
        ),
        *(
            rule(f"{layer.name}_crs_present", "crs_present", f"{{layer: {layer.name}}}")
            for layer in layers
            if layer.geometries is not None
        ),
    )

    assert evaluate(dataset, contract_bytes) == validate(package, contract_bytes)


def test_an_unreadable_in_memory_value_fails_evaluation_as_its_geopackage_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "dataset.gpkg"
    geopackage(path, Layer("records", {"code": ["a", "b"]}))
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute('ALTER TABLE "records" ADD COLUMN "payload" BLOB')
    native_read = pyogrio.raw.read

    def read_text_as_binary(*args: object, **kwargs: object) -> tuple[object, ...]:
        # GDAL itself reads text stored in a BLOB column as bytes, so only a mistyped
        # native read makes the adapter keep an unreadable value.
        metadata, fids, geometry, field_data = native_read(*args, **kwargs)
        replaced = list(field_data)
        replaced[list(metadata["fields"]).index("payload")] = np.asarray(
            ["text", None], dtype=object
        )
        return metadata, fids, geometry, replaced

    monkeypatch.setattr(pyogrio.raw, "read", read_text_as_binary)
    unreadable = TechnicalFailure(
        "delivery_package_unreadable",
        "Delivery Package field value has an invalid source representation.",
    )
    dataset = build_dataset(
        build_layer(
            "records",
            fields=[
                build_field(
                    "code",
                    _LogicalType.STRING,
                    ["a", "b"],
                    source_type=_SourceType("OFTString", "OFSTNone"),
                ),
                build_field(
                    "payload",
                    _LogicalType.BINARY,
                    [_UnreadableValue(unreadable), None],
                    source_type=_SourceType("OFTBinary", "OFSTNone"),
                ),
            ],
        ),
        format="geopackage",
        content_sha256=f"sha256:{sha256(path.read_bytes()).hexdigest()}",
    )
    rules = (
        rule("records_required", "required_layers", "{layers: [records]}"),
        rule("payload_required", "required_columns", "{layer: records, columns: [payload]}"),
    )
    not_reading_payloads = contract(*rules)
    reading_payloads = contract(
        *rules,
        rule(
            "payloads_unique",
            "unique_values",
            "{layer: records, field: payload, null_policy: ignore}",
        ),
    )

    assert evaluate(dataset, not_reading_payloads) == validate(
        path.read_bytes(), not_reading_payloads
    )
    with pytest.raises(TechnicalFailure) as public:
        validate(path.read_bytes(), reading_payloads)
    with pytest.raises(TechnicalFailure) as entry:
        evaluate(dataset, reading_payloads)
    assert (entry.value.code, entry.value.message) == (public.value.code, public.value.message)
