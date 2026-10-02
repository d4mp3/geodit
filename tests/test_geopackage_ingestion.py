from __future__ import annotations

import sqlite3
import struct
from pathlib import Path

import numpy as np
import pyogrio.raw
import pytest
from shapely import from_wkt, to_wkb
from shapely.geometry import LineString, Point, Polygon

from conformance_surfaces import validate_through_core_and_cli
from geolint_core import (
    ExecutionControl,
    ResourceBudget,
    TechnicalFailure,
    ValidationResult,
    Verdict,
)


def _geopackage_bytes(path: Path) -> bytes:
    geometries = np.asarray(
        [to_wkb(Point(1, 2)), None, to_wkb(Point())],
        dtype=object,
    )
    names = np.asarray(["first", "missing", "third"], dtype=object)
    name_mask = np.asarray([False, True, False])
    sequence = np.asarray([2, 1, 3], dtype=np.int64)
    enabled = np.asarray([True, False, True], dtype=np.bool_)
    pyogrio.raw.write(
        path,
        geometries,
        [names, sequence, enabled],
        ["Exact Name", "source_order", "Enabled"],
        field_mask=[name_mask, None, None],
        layer="Points Exact",
        driver="GPKG",
        geometry_type="Point",
        crs="EPSG:2180",
    )
    pyogrio.raw.write(
        path,
        None,
        [np.asarray(["alpha", "beta"], dtype=object)],
        ["Code Value"],
        layer="Lookup Exact",
        driver="GPKG",
        append=True,
    )
    return path.read_bytes()


def _geometry_state_geopackage_bytes(path: Path) -> bytes:
    _geopackage_bytes(path)
    geometries = np.asarray(
        [
            None,
            to_wkb(Point()),
            to_wkb(Polygon([(0, 0), (2, 2), (2, 0), (0, 2), (0, 0)])),
            to_wkb(Point(1, 2, 3)),
            to_wkb(Point(4, 5)),
            to_wkb(LineString([(0, 0), (1, 1)])),
        ],
        dtype=object,
    )
    pyogrio.raw.write(
        path,
        geometries,
        [np.arange(6, dtype=np.int64)],
        ["sequence"],
        layer="Geometry States",
        driver="GPKG",
        geometry_type="Unknown",
        crs="EPSG:2180",
        append=True,
        layer_options={"SPATIAL_INDEX": "NO"},
    )
    measured_point_wkb = to_wkb(from_wkt("POINT M (4 5 6)"), flavor="iso")
    geopackage_header = b"GP\x00\x01" + struct.pack("<i", 2180)
    with sqlite3.connect(path) as connection:
        connection.execute(
            'UPDATE "Geometry States" SET geom = ? WHERE fid = 5',
            (geopackage_header + measured_point_wkb,),
        )
    return path.read_bytes()


def _contract_bytes(rules: str) -> bytes:
    return f"""\
schema_version: 1
contract_id: phase01-reference
contract_version: 1.0.0
expected_crs: EPSG:2180
rules:
{rules}
""".encode()


def _rule(rule_id: str, rule_type: str, config: str) -> str:
    return f"""\
  - rule_id: {rule_id}
    type: {rule_type}
    severity: error
    suggested_action: Correct the source data.
    config: {config}
"""


def _present(layer: str, *fields: str) -> str:
    rule_id = layer.lower().replace(" ", "_")
    rules = _rule(f"{rule_id}_present", "required_layers", f'{{layers: ["{layer}"]}}')
    if fields:
        columns = ", ".join(f'"{field}"' for field in fields)
        rules += _rule(
            f"{rule_id}_fields_present",
            "required_columns",
            f'{{layer: "{layer}", columns: [{columns}]}}',
        )
    return rules


def _validate(package_bytes: bytes, contract_bytes: bytes) -> ValidationResult:
    return validate_through_core_and_cli(
        package_bytes,
        contract_bytes,
        resource_budget=ResourceBudget.phase01_local_v1(),
        execution_control=ExecutionControl(max_elapsed_seconds=5.0),
    )


def test_public_validation_reports_geopackage_content_as_its_format(
    tmp_path: Path,
    valid_contract_bytes: bytes,
) -> None:
    package_bytes = _geopackage_bytes(tmp_path / "source.gpkg")

    result = _validate(package_bytes, valid_contract_bytes)

    assert result.provenance.details["delivery_package_format"] == "geopackage"


def test_public_validation_accepts_geopackage_content_without_a_filename(
    tmp_path: Path,
    valid_contract_bytes: bytes,
) -> None:
    package_bytes = _geopackage_bytes(tmp_path / "source.gpkg")

    result = validate_through_core_and_cli(
        package_bytes,
        valid_contract_bytes,
        resource_budget=ResourceBudget.phase01_local_v1(),
        execution_control=ExecutionControl(max_elapsed_seconds=1.0),
    )

    assert result.verdict is Verdict.FAIL
    assert len(result.findings) == 1
    assert result.findings[0].target == {"kind": "layer", "layer": "lines"}


@pytest.mark.parametrize("application_id", [b"GP10", b"GP11"])
def test_public_validation_accepts_legacy_geopackage_application_ids(
    tmp_path: Path,
    valid_contract_bytes: bytes,
    application_id: bytes,
) -> None:
    package_bytes = _geopackage_bytes(tmp_path / "source.gpkg")
    legacy_package_bytes = package_bytes[:68] + application_id + package_bytes[72:]

    result = validate_through_core_and_cli(
        legacy_package_bytes,
        valid_contract_bytes,
        resource_budget=ResourceBudget.phase01_local_v1(),
        execution_control=ExecutionControl(max_elapsed_seconds=1.0),
    )

    assert result.verdict is Verdict.FAIL
    assert len(result.findings) == 1
    assert result.findings[0].target == {"kind": "layer", "layer": "lines"}


def test_public_validation_finds_layers_and_fields_by_their_exact_names(
    tmp_path: Path,
) -> None:
    package_bytes = _geopackage_bytes(tmp_path / "source.gpkg")
    contract_bytes = _contract_bytes(
        _rule("layers", "required_layers", '{layers: ["Points Exact", "Lookup Exact"]}')
        + _rule(
            "point_fields",
            "required_columns",
            '{layer: "Points Exact", columns: ["Exact Name", source_order, Enabled]}',
        )
        + _rule(
            "lookup_fields", "required_columns", '{layer: "Lookup Exact", columns: ["Code Value"]}'
        )
    )

    result = _validate(package_bytes, contract_bytes)

    assert result.verdict is Verdict.PASS
    assert result.findings == ()


def test_public_validation_reads_values_and_nulls_in_source_feature_order(
    tmp_path: Path,
) -> None:
    package_bytes = _geopackage_bytes(tmp_path / "source.gpkg")
    contract_bytes = _contract_bytes(
        _rule(
            "names_unique",
            "unique_values",
            '{layer: "Points Exact", field: "Exact Name", null_policy: reject}',
        )
        + _rule(
            "order_unique",
            "unique_values",
            '{layer: "Points Exact", field: source_order, null_policy: reject}',
        )
        + _rule(
            "codes_unique",
            "unique_values",
            '{layer: "Lookup Exact", field: "Code Value", null_policy: reject}',
        )
        + _present("Points Exact", "Exact Name", "source_order")
        + _present("Lookup Exact", "Code Value")
    )

    result = _validate(package_bytes, contract_bytes)

    assert [(finding.rule_id, finding.target) for finding in result.findings] == [
        (
            "names_unique",
            {"kind": "feature", "layer": "Points Exact", "feature_ref": {"index": 1}},
        ),
    ]


def test_public_validation_reports_declared_ogr_field_types(tmp_path: Path) -> None:
    package_bytes = _geopackage_bytes(tmp_path / "source.gpkg")
    contract_bytes = _contract_bytes(
        "".join(
            _rule(
                f"field_{position}",
                "field_types",
                f'{{layer: "Points Exact", field: "{field}", expected_type: binary}}',
            )
            for position, field in enumerate(("Exact Name", "source_order", "Enabled"))
        )
        + _present("Points Exact", "Exact Name", "source_order", "Enabled")
    )

    result = _validate(package_bytes, contract_bytes)

    assert [
        (finding.details["actual_ogr_type"], finding.details["actual_ogr_subtype"])
        for finding in result.findings
    ] == [
        ("OFTString", "OFSTNone"),
        ("OFTInteger64", "OFSTNone"),
        ("OFTInteger", "OFSTBoolean"),
    ]


def test_public_validation_reads_crs_and_null_and_empty_geometries(tmp_path: Path) -> None:
    package_bytes = _geopackage_bytes(tmp_path / "source.gpkg")
    contract_bytes = _contract_bytes(
        _rule("crs_present", "crs_present", '{layer: "Points Exact"}')
        + _rule("crs_matches", "crs_matches", '{layer: "Points Exact"}')
        + _rule("geometry_valid", "geometry_valid", '{layer: "Points Exact"}')
        + _rule("geometry_not_empty", "geometry_not_empty", '{layer: "Points Exact"}')
        + _present("Points Exact")
    )

    result = _validate(package_bytes, contract_bytes)

    assert [(finding.rule_id, finding.target["feature_ref"]) for finding in result.findings] == [
        ("geometry_not_empty", {"index": 1}),
        ("geometry_not_empty", {"index": 2}),
    ]


def test_public_validation_reads_invalid_z_m_and_mixed_geometries(tmp_path: Path) -> None:
    package_bytes = _geometry_state_geopackage_bytes(tmp_path / "source.gpkg")
    contract_bytes = _contract_bytes(
        _rule("geometry_valid", "geometry_valid", '{layer: "Geometry States"}')
        + _rule("geometry_not_empty", "geometry_not_empty", '{layer: "Geometry States"}')
        + _present("Geometry States")
    )

    result = _validate(package_bytes, contract_bytes)

    assert [(finding.rule_id, finding.target["feature_ref"]) for finding in result.findings] == [
        ("geometry_valid", {"index": 2}),
        ("geometry_not_empty", {"index": 0}),
        ("geometry_not_empty", {"index": 1}),
    ]


def test_public_validation_rejects_an_unreadable_discovered_layer_atomically(
    tmp_path: Path,
    valid_contract_bytes: bytes,
) -> None:
    package_path = tmp_path / "source.gpkg"
    _geopackage_bytes(package_path)
    pyogrio.raw.write(
        package_path,
        np.asarray([to_wkb(Point(1, 2))], dtype=object),
        [np.asarray([1], dtype=np.int64)],
        ["sequence"],
        layer="Unreadable Later",
        driver="GPKG",
        geometry_type="Point",
        crs="EPSG:2180",
        append=True,
        layer_options={"SPATIAL_INDEX": "NO"},
    )
    with sqlite3.connect(package_path) as connection:
        connection.execute(
            'UPDATE "Unreadable Later" SET geom = ? WHERE fid = 1',
            (b"not a GeoPackage geometry",),
        )

    with pytest.raises(TechnicalFailure) as error:
        validate_through_core_and_cli(
            package_path.read_bytes(),
            valid_contract_bytes,
            resource_budget=ResourceBudget.phase01_local_v1(),
            execution_control=ExecutionControl(max_elapsed_seconds=1.0),
        )

    assert error.value.code == "delivery_package_unreadable"


def test_public_validation_rejects_a_conflicting_geometry_srs_id(
    tmp_path: Path,
    valid_contract_bytes: bytes,
) -> None:
    package_path = tmp_path / "source.gpkg"
    _geometry_state_geopackage_bytes(package_path)
    with sqlite3.connect(package_path) as connection:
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
            resource_budget=ResourceBudget.phase01_local_v1(),
            execution_control=ExecutionControl(max_elapsed_seconds=1.0),
        )

    assert error.value.code == "delivery_package_unreadable"


def test_public_validation_rejects_reserved_geometry_header_flags(
    tmp_path: Path,
    valid_contract_bytes: bytes,
) -> None:
    package_path = tmp_path / "source.gpkg"
    _geometry_state_geopackage_bytes(package_path)
    with sqlite3.connect(package_path) as connection:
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
            resource_budget=ResourceBudget.phase01_local_v1(),
            execution_control=ExecutionControl(max_elapsed_seconds=1.0),
        )

    assert error.value.code == "delivery_package_unreadable"
