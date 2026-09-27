from __future__ import annotations

import stat
import warnings
from collections.abc import Mapping, Sequence
from dataclasses import replace
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import numpy as np
import pyogrio.raw
import pytest
from shapely import to_wkb
from shapely.geometry import Point
from typer.testing import CliRunner

from geolint_cli.main import cli
from geolint_core import (
    ExecutionControl,
    ResourceBudget,
    TechnicalFailure,
    ValidationResult,
    Verdict,
    validate_delivery_package,
)


def _write_layer(path: Path, *, driver: str, layer: str | None = None) -> None:
    pyogrio.raw.write(
        path,
        np.asarray([to_wkb(Point(1, 2))], dtype=object),
        [
            np.asarray(["first"], dtype=object),
            np.asarray([1], dtype=np.int64),
        ],
        ["name", "sequence"],
        layer=layer,
        driver=driver,
        geometry_type="Point",
        crs="EPSG:2180",
    )


def _create_shapefile_members(tmp_path: Path, *, stem: str = "lines") -> dict[str, bytes]:
    source_directory = tmp_path / f"shapefile-{stem}"
    source_directory.mkdir()
    _write_layer(source_directory / f"{stem}.shp", driver="ESRI Shapefile")
    return {
        path.name: path.read_bytes()
        for path in source_directory.iterdir()
        if path.suffix.lower() in {".shp", ".shx", ".dbf", ".prj", ".cpg"}
    }


@pytest.fixture
def shapefile_members(tmp_path: Path) -> dict[str, bytes]:
    return _create_shapefile_members(tmp_path)


def _zip_bytes(
    members: Mapping[str, bytes] | Sequence[tuple[ZipInfo | str, bytes]],
) -> bytes:
    buffer = BytesIO()
    entries = members.items() if isinstance(members, Mapping) else members
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        for member, content in entries:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                archive.writestr(member, content)
    return buffer.getvalue()


def _mark_zip_encrypted(source: bytes) -> bytes:
    encrypted = bytearray(source)
    for signature, flag_offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        position = 0
        while (position := source.find(signature, position)) >= 0:
            flags = int.from_bytes(
                encrypted[position + flag_offset : position + flag_offset + 2], "little"
            )
            encrypted[position + flag_offset : position + flag_offset + 2] = (flags | 1).to_bytes(
                2, "little"
            )
            position += len(signature)
    return bytes(encrypted)


def _validate(package_bytes: bytes, contract_bytes: bytes) -> ValidationResult:
    return validate_delivery_package(
        package_bytes,
        contract_bytes,
        resource_budget=ResourceBudget.phase01_local_v1(),
        execution_control=ExecutionControl(max_elapsed_seconds=5.0),
    )


def test_public_validation_accepts_a_complete_shapefile_zip_without_crs(
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
) -> None:
    shapefile_members.pop("lines.prj")

    result = _validate(_zip_bytes(shapefile_members), valid_contract_bytes)

    assert result.verdict is Verdict.PASS
    assert result.provenance.details["delivery_package_format"] == "shapefile_zip"


def test_public_validation_accepts_uppercase_shapefile_extensions(
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
) -> None:
    members = {
        f"{Path(name).stem}{Path(name).suffix.upper()}": content
        for name, content in shapefile_members.items()
    }

    result = _validate(_zip_bytes(members), valid_contract_bytes)

    assert result.verdict is Verdict.PASS


@pytest.mark.parametrize(
    "unsafe_name",
    [
        "/lines.shp",
        "../lines.shp",
        "nested/../../lines.shp",
        "C:/lines.shp",
        "nested\\lines.shp",
    ],
)
def test_public_validation_rejects_unsafe_archive_paths_atomically(
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
    unsafe_name: str,
) -> None:
    shapefile_members[unsafe_name] = shapefile_members.pop("lines.shp")

    with pytest.raises(TechnicalFailure) as error:
        _validate(_zip_bytes(shapefile_members), valid_contract_bytes)

    assert error.value.code == "delivery_package_unreadable"


@pytest.mark.parametrize(
    "colliding_names",
    [
        ("lines.shp", "lines.shp"),
        ("lines.shp", "LINES.SHP"),
    ],
)
def test_public_validation_rejects_duplicate_or_case_colliding_members(
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
    colliding_names: tuple[str, str],
) -> None:
    shp = shapefile_members.pop("lines.shp")
    entries: list[tuple[ZipInfo | str, bytes]] = list(shapefile_members.items())
    entries.extend((name, shp) for name in colliding_names)

    with pytest.raises(TechnicalFailure) as error:
        _validate(_zip_bytes(entries), valid_contract_bytes)

    assert error.value.code == "delivery_package_unreadable"


def test_public_validation_rejects_encrypted_members(
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
) -> None:
    package = _mark_zip_encrypted(_zip_bytes(shapefile_members))

    with pytest.raises(TechnicalFailure) as error:
        _validate(package, valid_contract_bytes)

    assert error.value.code == "delivery_package_unreadable"


@pytest.mark.parametrize("mode", [stat.S_IFLNK | 0o777, stat.S_IFIFO | 0o600])
def test_public_validation_rejects_linked_or_special_members(
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
    mode: int,
) -> None:
    shp = shapefile_members.pop("lines.shp")
    special = ZipInfo("lines.shp")
    special.create_system = 3
    special.external_attr = mode << 16
    entries: list[tuple[ZipInfo | str, bytes]] = list(shapefile_members.items())
    entries.append((special, shp))

    with pytest.raises(TechnicalFailure) as error:
        _validate(_zip_bytes(entries), valid_contract_bytes)

    assert error.value.code == "delivery_package_unreadable"


@pytest.mark.parametrize("removed_member", ["lines.shp", "lines.shx", "lines.dbf"])
def test_public_validation_rejects_incomplete_or_orphaned_shapefiles(
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
    removed_member: str,
) -> None:
    shapefile_members.pop(removed_member)

    with pytest.raises(TechnicalFailure) as error:
        _validate(_zip_bytes(shapefile_members), valid_contract_bytes)

    assert error.value.code == "delivery_package_unreadable"


def test_public_validation_rejects_ambiguous_layer_names(
    tmp_path: Path,
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
) -> None:
    duplicate_layer = _create_shapefile_members(tmp_path, stem="other")
    entries = list(shapefile_members.items()) + [
        (f"nested/lines{Path(name).suffix}", content) for name, content in duplicate_layer.items()
    ]

    with pytest.raises(TechnicalFailure) as error:
        _validate(_zip_bytes(entries), valid_contract_bytes)

    assert error.value.code == "delivery_package_unreadable"


def test_public_validation_rejects_ambiguous_field_names(
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
) -> None:
    dbf = bytearray(shapefile_members["lines.dbf"])
    dbf[64:75] = dbf[32:43]
    shapefile_members["lines.dbf"] = bytes(dbf)

    with pytest.raises(TechnicalFailure) as error:
        _validate(_zip_bytes(shapefile_members), valid_contract_bytes)

    assert error.value.code == "delivery_package_unreadable"


def test_public_validation_rejects_unsupported_archive_content(
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
) -> None:
    shapefile_members["notes.txt"] = b"not part of a Shapefile"

    with pytest.raises(TechnicalFailure) as error:
        _validate(_zip_bytes(shapefile_members), valid_contract_bytes)

    assert error.value.code == "delivery_package_unreadable"


@pytest.mark.parametrize(
    ("member_name", "corrupt_content"),
    [
        ("lines.prj", b"not a coordinate reference system"),
        ("lines.cpg", b"not-an-encoding"),
        ("lines.cpg", b"rot_13"),
        ("lines.cpg", b"base64_codec"),
        ("lines.cpg", b"idna"),
        ("lines.cpg", b"punycode"),
    ],
)
def test_public_validation_rejects_corrupt_optional_sidecars(
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
    member_name: str,
    corrupt_content: bytes,
) -> None:
    shapefile_members[member_name] = corrupt_content

    with pytest.raises(TechnicalFailure) as error:
        _validate(_zip_bytes(shapefile_members), valid_contract_bytes)

    assert error.value.code == "delivery_package_unreadable"


def test_public_validation_accepts_archive_limits_at_equality(
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
) -> None:
    package = _zip_bytes(shapefile_members)
    budget = replace(
        ResourceBudget.phase01_local_v1(),
        max_source_bytes=len(package),
        max_archive_entries=len(shapefile_members),
        max_expanded_archive_bytes=sum(map(len, shapefile_members.values())),
    )

    result = validate_delivery_package(
        package,
        valid_contract_bytes,
        resource_budget=budget,
        execution_control=ExecutionControl(max_elapsed_seconds=5.0),
    )

    assert result.verdict is Verdict.PASS


@pytest.mark.parametrize(
    "limited_field",
    ["max_source_bytes", "max_archive_entries", "max_expanded_archive_bytes"],
)
def test_public_validation_rejects_archives_over_resource_limits(
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
    limited_field: str,
) -> None:
    package = _zip_bytes(shapefile_members)
    limits = {
        "max_source_bytes": len(package),
        "max_archive_entries": len(shapefile_members),
        "max_expanded_archive_bytes": sum(map(len, shapefile_members.values())),
    }
    budget = replace(
        ResourceBudget.phase01_local_v1(),
        **{limited_field: limits[limited_field] - 1},
    )

    with pytest.raises(TechnicalFailure) as error:
        validate_delivery_package(
            package,
            valid_contract_bytes,
            resource_budget=budget,
            execution_control=ExecutionControl(max_elapsed_seconds=5.0),
        )

    assert error.value.code == "validation_work_limit_exceeded"


def test_public_validation_rejects_corrupt_zip_content(
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
) -> None:
    package = bytearray(_zip_bytes(shapefile_members))
    package[len(package) // 2] ^= 0xFF

    with pytest.raises(TechnicalFailure) as error:
        _validate(bytes(package), valid_contract_bytes)

    assert error.value.code == "delivery_package_unreadable"


def test_geopackage_and_shapefile_zip_have_equivalent_validation_semantics(
    tmp_path: Path,
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
) -> None:
    geopackage_path = tmp_path / "baseline.gpkg"
    _write_layer(geopackage_path, driver="GPKG", layer="lines")

    geopackage_result = _validate(geopackage_path.read_bytes(), valid_contract_bytes)
    shapefile_result = _validate(
        _zip_bytes(shapefile_members),
        valid_contract_bytes,
    )

    assert shapefile_result.verdict is geopackage_result.verdict is Verdict.PASS
    assert shapefile_result.rule_outcomes == geopackage_result.rule_outcomes
    assert shapefile_result.findings == geopackage_result.findings
    assert shapefile_result.summary == geopackage_result.summary


def test_cli_detects_shapefile_zip_content_after_renaming(
    tmp_path: Path,
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
) -> None:
    delivery_path = tmp_path / "renamed.gpkg"
    contract_path = tmp_path / "contract.yml"
    delivery_path.write_bytes(_zip_bytes(shapefile_members))
    contract_path.write_bytes(valid_contract_bytes)

    result = CliRunner().invoke(
        cli,
        ["validate", str(delivery_path), "--contract", str(contract_path)],
    )

    assert result.exit_code == 0
    assert b'"delivery_package_format":"shapefile_zip"' in result.stdout_bytes
    assert result.stderr_bytes == b""


def test_cli_detects_geopackage_content_after_renaming(
    tmp_path: Path,
    valid_contract_bytes: bytes,
) -> None:
    source_path = tmp_path / "source.gpkg"
    delivery_path = tmp_path / "renamed.zip"
    contract_path = tmp_path / "contract.yml"
    _write_layer(source_path, driver="GPKG", layer="lines")
    source_path.rename(delivery_path)
    contract_path.write_bytes(valid_contract_bytes)

    result = CliRunner().invoke(
        cli,
        ["validate", str(delivery_path), "--contract", str(contract_path)],
    )

    assert result.exit_code == 0
    assert b'"delivery_package_format":"geopackage"' in result.stdout_bytes
    assert result.stderr_bytes == b""
