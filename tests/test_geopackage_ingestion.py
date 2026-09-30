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
    Verdict,
)
from geolint_core._ingestion import ingest_delivery_package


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


def test_ingestion_detects_geopackage_from_bytes(tmp_path: Path) -> None:
    package_bytes = _geopackage_bytes(tmp_path / "source.gpkg")

    snapshot = ingest_delivery_package(package_bytes)

    assert getattr(snapshot, "format", None) == "geopackage"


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


def test_ingestion_preserves_all_layer_names_in_discovery_order(tmp_path: Path) -> None:
    package_bytes = _geopackage_bytes(tmp_path / "source.gpkg")

    snapshot = ingest_delivery_package(package_bytes)

    layers = getattr(snapshot, "layers", ())
    assert tuple(layer.name for layer in layers) == ("Points Exact", "Lookup Exact")


def test_ingestion_preserves_fields_values_and_feature_order(tmp_path: Path) -> None:
    package_bytes = _geopackage_bytes(tmp_path / "source.gpkg")

    snapshot = ingest_delivery_package(package_bytes)

    points, lookup = snapshot.layers
    assert tuple(field.name for field in points.fields) == (
        "Exact Name",
        "source_order",
        "Enabled",
    )
    assert points.fields[0].values.tolist() == ["first", None, "third"]
    assert points.fields[1].values.tolist() == [2, 1, 3]
    assert points.feature_count == 3
    assert tuple(field.name for field in lookup.fields) == ("Code Value",)
    assert lookup.fields[0].values.tolist() == ["alpha", "beta"]
    assert lookup.feature_count == 2
    assert all(
        not field.values.flags.writeable for layer in snapshot.layers for field in layer.fields
    )


def test_ingestion_preserves_declared_field_types(tmp_path: Path) -> None:
    package_bytes = _geopackage_bytes(tmp_path / "source.gpkg")

    snapshot = ingest_delivery_package(package_bytes)

    points = snapshot.layers[0]
    assert tuple(field.ogr_type for field in points.fields) == (
        "OFTString",
        "OFTInteger64",
        "OFTInteger",
    )
    assert tuple(field.ogr_subtype for field in points.fields) == (
        "OFSTNone",
        "OFSTNone",
        "OFSTBoolean",
    )


def test_ingestion_preserves_crs_and_geometry_states(tmp_path: Path) -> None:
    package_bytes = _geopackage_bytes(tmp_path / "source.gpkg")

    snapshot = ingest_delivery_package(package_bytes)

    points, lookup = snapshot.layers
    assert points.geometry is not None
    assert points.geometry.crs == "EPSG:2180"
    assert points.geometry.declared_type == "Point"
    assert points.geometry.states[0].geometry_type == "Point"
    assert points.geometry.states[0].srs_id == 2180
    assert points.geometry.states[0].is_valid is True
    assert points.geometry.states[1].is_null is True
    assert points.geometry.states[1].srs_id is None
    assert points.geometry.states[2].is_empty is True
    assert not points.geometry.values.flags.writeable
    assert lookup.geometry is None


def test_ingestion_preserves_invalid_z_m_and_mixed_geometry_observations(
    tmp_path: Path,
) -> None:
    package_bytes = _geometry_state_geopackage_bytes(tmp_path / "source.gpkg")

    snapshot = ingest_delivery_package(package_bytes)

    layer = next(layer for layer in snapshot.layers if layer.name == "Geometry States")
    assert layer.geometry is not None
    states = layer.geometry.states
    assert states[0].is_null is True
    assert states[1].is_empty is True
    assert states[2].geometry_type == "Polygon"
    assert states[2].is_valid is False
    assert states[3].has_z is True
    assert states[4].has_m is True
    assert states[5].geometry_type == "LineString"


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
