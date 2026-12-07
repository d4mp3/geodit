from __future__ import annotations

import sqlite3
import struct
from contextlib import closing
from pathlib import Path

import numpy as np
import pytest
from pyproj import CRS
from shapely import from_wkt, to_wkb
from shapely.geometry import LineString, Point, Polygon

from geodit_core import (
    FeatureTarget,
    LayerTarget,
    ResourceBudget,
    SourceType,
    TechnicalFailure,
    Verdict,
)
from geodit_core._dataset import _CrsStatus, _LogicalType
from geodit_core._dataset_artifact import read_dataset_artifact
from support.contracts import contract, rule
from support.dataset_artifacts import Layer, declare_json_column, geopackage
from support.validation import validate_through_core_and_cli

_POINTS = Layer(
    "Points Exact",
    {
        "Exact Name": ["first", None, "third"],
        "source_order": [2, 1, 3],
        "Enabled": [True, False, True],
    },
    [Point(1, 2), None, Point()],
    geometry_type="Point",
)
_LOOKUP = Layer("Lookup Exact", {"Code Value": ["alpha", "beta"]})
_GEOMETRY_STATES = Layer(
    "Geometry States",
    {"sequence": np.arange(6, dtype=np.int64)},
    [
        None,
        Point(),
        Polygon([(0, 0), (2, 2), (2, 0), (0, 2), (0, 0)]),
        Point(1, 2, 3),
        Point(4, 5),
        LineString([(0, 0), (1, 1)]),
    ],
)


def _geometry_state_geopackage_bytes(path: Path) -> bytes:
    geopackage(path, _POINTS, _LOOKUP, _GEOMETRY_STATES, spatial_index=False)
    measured_point_wkb = to_wkb(from_wkt("POINT M (4 5 6)"), flavor="iso")
    geopackage_header = b"GP\x00\x01" + struct.pack("<i", 2180)
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            'UPDATE "Geometry States" SET geom = ? WHERE fid = 5',
            (geopackage_header + measured_point_wkb,),
        )
    return path.read_bytes()


def _present(layer: str, *fields: str) -> str:
    rule_id = layer.lower().replace(" ", "_")
    rules = rule(f"{rule_id}_present", "required_layers", f'{{layers: ["{layer}"]}}')
    if fields:
        columns = ", ".join(f'"{field}"' for field in fields)
        rules += rule(
            f"{rule_id}_fields_present",
            "required_columns",
            f'{{layer: "{layer}", columns: [{columns}]}}',
        )
    return rules


def test_public_validation_reports_geopackage_content_as_its_format(
    tmp_path: Path,
    valid_contract_bytes: bytes,
) -> None:
    package_bytes = geopackage(tmp_path / "source.gpkg", _POINTS, _LOOKUP)

    result = validate_through_core_and_cli(package_bytes, valid_contract_bytes)

    assert result.provenance.dataset_artifact_format == "geopackage"


def test_public_validation_accepts_geopackage_content_without_a_filename(
    tmp_path: Path,
    valid_contract_bytes: bytes,
) -> None:
    package_bytes = geopackage(tmp_path / "source.gpkg", _POINTS, _LOOKUP)

    result = validate_through_core_and_cli(
        package_bytes,
        valid_contract_bytes,
    )

    assert result.verdict is Verdict.FAIL
    assert len(result.findings) == 1
    assert result.findings[0].target == LayerTarget("lines")


@pytest.mark.parametrize("application_id", [b"GP10", b"GP11"])
def test_public_validation_accepts_legacy_geopackage_application_ids(
    tmp_path: Path,
    valid_contract_bytes: bytes,
    application_id: bytes,
) -> None:
    package_bytes = geopackage(tmp_path / "source.gpkg", _POINTS, _LOOKUP)
    legacy_package_bytes = package_bytes[:68] + application_id + package_bytes[72:]

    result = validate_through_core_and_cli(
        legacy_package_bytes,
        valid_contract_bytes,
    )

    assert result.verdict is Verdict.FAIL
    assert len(result.findings) == 1
    assert result.findings[0].target == LayerTarget("lines")


def test_public_validation_finds_layers_and_fields_by_their_exact_names(
    tmp_path: Path,
) -> None:
    package_bytes = geopackage(tmp_path / "source.gpkg", _POINTS, _LOOKUP)
    contract_bytes = contract(
        rule("layers", "required_layers", '{layers: ["Points Exact", "Lookup Exact"]}')
        + rule(
            "point_fields",
            "required_columns",
            '{layer: "Points Exact", columns: ["Exact Name", source_order, Enabled]}',
        )
        + rule(
            "lookup_fields", "required_columns", '{layer: "Lookup Exact", columns: ["Code Value"]}'
        )
    )

    result = validate_through_core_and_cli(package_bytes, contract_bytes)

    assert result.verdict is Verdict.PASS
    assert result.findings == ()


def test_public_validation_reads_values_and_nulls_in_source_feature_order(
    tmp_path: Path,
) -> None:
    package_bytes = geopackage(tmp_path / "source.gpkg", _POINTS, _LOOKUP)
    contract_bytes = contract(
        rule(
            "names_unique",
            "unique_values",
            '{layer: "Points Exact", field: "Exact Name", null_policy: reject}',
        )
        + rule(
            "order_unique",
            "unique_values",
            '{layer: "Points Exact", field: source_order, null_policy: reject}',
        )
        + rule(
            "codes_unique",
            "unique_values",
            '{layer: "Lookup Exact", field: "Code Value", null_policy: reject}',
        )
        + _present("Points Exact", "Exact Name", "source_order")
        + _present("Lookup Exact", "Code Value")
    )

    result = validate_through_core_and_cli(package_bytes, contract_bytes)

    assert [(finding.rule_id, finding.target) for finding in result.findings] == [
        ("names_unique", FeatureTarget("Points Exact", 1)),
    ]


def test_public_validation_reports_declared_ogr_field_types(tmp_path: Path) -> None:
    package_bytes = geopackage(tmp_path / "source.gpkg", _POINTS, _LOOKUP)
    contract_bytes = contract(
        "".join(
            rule(
                f"field_{position}",
                "field_types",
                f'{{layer: "Points Exact", field: "{field}", expected_type: binary}}',
            )
            for position, field in enumerate(("Exact Name", "source_order", "Enabled"))
        )
        + _present("Points Exact", "Exact Name", "source_order", "Enabled")
    )

    result = validate_through_core_and_cli(package_bytes, contract_bytes)

    assert [finding.details["actual_source_type"] for finding in result.findings] == [
        SourceType("OFTString", "OFSTNone"),
        SourceType("OFTInteger64", "OFSTNone"),
        SourceType("OFTInteger", "OFSTBoolean"),
    ]


def test_ogr_field_types_read_as_logical_types_with_their_canonical_values(
    tmp_path: Path,
) -> None:
    path = tmp_path / "source.gpkg"
    int64 = np.iinfo(np.int64)
    geopackage(
        path,
        Layer(
            "records",
            {
                "boolean": np.ma.masked_array(
                    np.asarray([True, False, True]), [False, True, False]
                ),
                "integer_32": np.asarray([1, 2, 3], dtype=np.int32),
                "integer_64": np.ma.masked_array(
                    np.asarray([7, 0, 7], dtype=np.int64), [False, True, False]
                ),
                # A null makes pyogrio widen the column to float64, which rounds the maximum up.
                "integer_64_limit": [int(int64.max), None, int(int64.min)],
                "real_32": np.asarray([0.1, 2.5, 0.1], dtype=np.float32),
                "real_64": np.asarray([np.nan, np.inf, -np.inf], dtype=np.float64),
                "string": ["1", None, " Same"],
                "text": [
                    "01",
                    "\N{LATIN SMALL LETTER E WITH ACUTE}",
                    "e\N{COMBINING ACUTE ACCENT}",
                ],
                "json": ['{"a": 1}', '{"a":1}', None],
                "date": np.ma.masked_array(
                    np.asarray(["2026-01-02", "2026-01-03", "2026-01-02"], dtype="datetime64[D]"),
                    [False, True, False],
                ),
                "datetime": np.ma.masked_array(
                    np.asarray(
                        ["2026-01-02T03:04:05", "2026-01-03T04:05:06", "2026-01-03T04:05:06"],
                        dtype="datetime64[s]",
                    ),
                    [False, False, True],
                ),
            },
        ),
    )
    declare_json_column(path, "records", "json")
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute('ALTER TABLE "records" ADD COLUMN "binary" BLOB')
        connection.execute('UPDATE "records" SET "binary" = ? WHERE fid = 1', (b"\x00\xff",))

    dataset = read_dataset_artifact(path.read_bytes(), ResourceBudget.phase01_local_v1())

    (layer,) = dataset.layers
    assert [
        (
            field.name,
            field.logical_type,
            str(field.source_type),
            [None if field.is_null(index) else field.value(index) for index in range(3)],
        )
        for field in layer.fields.values()
    ] == [
        ("boolean", _LogicalType.BOOLEAN, "OFTInteger/OFSTBoolean", [True, None, True]),
        ("integer_32", _LogicalType.INTEGER, "OFTInteger/OFSTNone", [1, 2, 3]),
        ("integer_64", _LogicalType.INTEGER, "OFTInteger64/OFSTNone", [7, None, 7]),
        (
            "integer_64_limit",
            _LogicalType.INTEGER,
            "OFTInteger64/OFSTNone",
            [2**63, None, -(2**63)],
        ),
        (
            "real_32",
            _LogicalType.REAL,
            "OFTReal/OFSTFloat32",
            [0.10000000149011612, 2.5, 0.10000000149011612],
        ),
        ("real_64", _LogicalType.REAL, "OFTReal/OFSTNone", [None, float("inf"), float("-inf")]),
        ("string", _LogicalType.STRING, "OFTString/OFSTNone", ["1", None, " Same"]),
        (
            "text",
            _LogicalType.STRING,
            "OFTString/OFSTNone",
            ["01", "\N{LATIN SMALL LETTER E WITH ACUTE}", "e\N{COMBINING ACUTE ACCENT}"],
        ),
        ("json", _LogicalType.JSON, "OFTString/OFSTJSON", ['{"a": 1}', '{"a":1}', None]),
        ("date", _LogicalType.DATE, "OFTDate/OFSTNone", ["2026-01-02", None, "2026-01-02"]),
        (
            "datetime",
            _LogicalType.DATETIME,
            "OFTDateTime/OFSTNone",
            ["2026-01-02T03:04:05.000", "2026-01-03T04:05:06.000", None],
        ),
        ("binary", _LogicalType.BINARY, "OFTBinary/OFSTNone", [b"\x00\xff", None, None]),
    ]


def test_public_validation_reads_crs_and_null_and_empty_geometries(tmp_path: Path) -> None:
    package_bytes = geopackage(tmp_path / "source.gpkg", _POINTS, _LOOKUP)
    contract_bytes = contract(
        rule("crs_present", "crs_present", '{layer: "Points Exact"}')
        + rule("crs_matches", "crs_matches", '{layer: "Points Exact"}')
        + rule("geometry_valid", "geometry_valid", '{layer: "Points Exact"}')
        + rule("geometry_not_empty", "geometry_not_empty", '{layer: "Points Exact"}')
        + _present("Points Exact")
    )

    result = validate_through_core_and_cli(package_bytes, contract_bytes)

    assert [(finding.rule_id, finding.target) for finding in result.findings] == [
        ("geometry_not_empty", FeatureTarget("Points Exact", 1)),
        ("geometry_not_empty", FeatureTarget("Points Exact", 2)),
    ]


def test_layer_crs_reads_as_a_usable_crs_equal_to_the_one_written(tmp_path: Path) -> None:
    written = {
        "geographic": "EPSG:4326",
        "axis_swapped": "OGC:CRS84",
        "authorityless": (
            "+proj=aeqd +lat_0=10.123 +lon_0=20.456 +datum=WGS84 +units=m +no_defs +type=crs"
        ),
    }
    package_bytes = geopackage(
        tmp_path / "source.gpkg",
        *(
            Layer(name, {"sequence": [1]}, [Point(1, 2)], geometry_type="Point", crs=crs)
            for name, crs in written.items()
        ),
    )

    dataset = read_dataset_artifact(package_bytes, ResourceBudget.phase01_local_v1())

    for layer in dataset.layers:
        assert layer.geometry is not None
        assert layer.geometry.crs_status is _CrsStatus.USABLE
        assert layer.geometry.crs is not None
        read, expected = CRS.from_user_input(layer.geometry.crs), CRS(written[layer.name])
        assert read.equals(expected)
        assert read.to_authority() == expected.to_authority()


def test_public_validation_reads_invalid_z_m_and_mixed_geometries(tmp_path: Path) -> None:
    package_bytes = _geometry_state_geopackage_bytes(tmp_path / "source.gpkg")
    contract_bytes = contract(
        rule("geometry_valid", "geometry_valid", '{layer: "Geometry States"}')
        + rule("geometry_not_empty", "geometry_not_empty", '{layer: "Geometry States"}')
        + _present("Geometry States")
    )

    result = validate_through_core_and_cli(package_bytes, contract_bytes)

    assert [(finding.rule_id, finding.target) for finding in result.findings] == [
        ("geometry_valid", FeatureTarget("Geometry States", 2)),
        ("geometry_not_empty", FeatureTarget("Geometry States", 0)),
        ("geometry_not_empty", FeatureTarget("Geometry States", 1)),
    ]


def test_public_validation_rejects_an_unreadable_discovered_layer_atomically(
    tmp_path: Path,
    valid_contract_bytes: bytes,
) -> None:
    package_path = tmp_path / "source.gpkg"
    geopackage(
        package_path,
        _POINTS,
        _LOOKUP,
        Layer("Unreadable Later", {"sequence": [1]}, [Point(1, 2)], geometry_type="Point"),
        spatial_index=False,
    )
    with closing(sqlite3.connect(package_path)) as connection, connection:
        connection.execute(
            'UPDATE "Unreadable Later" SET geom = ? WHERE fid = 1',
            (b"not a GeoPackage geometry",),
        )

    with pytest.raises(TechnicalFailure) as error:
        validate_through_core_and_cli(
            package_path.read_bytes(),
            valid_contract_bytes,
        )

    assert error.value.code == "dataset_artifact_unreadable"


def test_public_validation_rejects_a_conflicting_geometry_srs_id(
    tmp_path: Path,
    valid_contract_bytes: bytes,
) -> None:
    package_path = tmp_path / "source.gpkg"
    _geometry_state_geopackage_bytes(package_path)
    with closing(sqlite3.connect(package_path)) as connection, connection:
        geometry_value = connection.execute(
            'SELECT geom FROM "Geometry States" WHERE fid = 4'
        ).fetchone()[0]
        conflicting_value = geometry_value[:4] + struct.pack("<i", 4326) + geometry_value[8:]
        connection.execute(
            'UPDATE "Geometry States" SET geom = ? WHERE fid = 4',
            (conflicting_value,),
        )

    with pytest.raises(TechnicalFailure) as error:
        validate_through_core_and_cli(
            package_path.read_bytes(),
            valid_contract_bytes,
        )

    assert error.value.code == "dataset_artifact_unreadable"


def test_public_validation_rejects_a_geometry_column_registered_with_a_text_srs_id(
    tmp_path: Path,
    valid_contract_bytes: bytes,
) -> None:
    dataset_artifact_path = tmp_path / "source.gpkg"
    _geometry_state_geopackage_bytes(dataset_artifact_path)
    with closing(sqlite3.connect(dataset_artifact_path)) as connection, connection:
        connection.execute(
            "UPDATE gpkg_geometry_columns SET srs_id = 'not an srs' "
            "WHERE table_name = 'Geometry States'"
        )

    with pytest.raises(TechnicalFailure) as error:
        validate_through_core_and_cli(
            dataset_artifact_path.read_bytes(),
            valid_contract_bytes,
        )

    assert error.value.code == "dataset_artifact_unreadable"


def test_public_validation_rejects_reserved_geometry_header_flags(
    tmp_path: Path,
    valid_contract_bytes: bytes,
) -> None:
    package_path = tmp_path / "source.gpkg"
    _geometry_state_geopackage_bytes(package_path)
    with closing(sqlite3.connect(package_path)) as connection, connection:
        geometry_value = connection.execute(
            'SELECT geom FROM "Geometry States" WHERE fid = 4'
        ).fetchone()[0]
        malformed_value = (
            geometry_value[:3] + bytes([geometry_value[3] | 0b10000000]) + geometry_value[4:]
        )
        connection.execute(
            'UPDATE "Geometry States" SET geom = ? WHERE fid = 4',
            (malformed_value,),
        )

    with pytest.raises(TechnicalFailure) as error:
        validate_through_core_and_cli(
            package_path.read_bytes(),
            valid_contract_bytes,
        )

    assert error.value.code == "dataset_artifact_unreadable"
