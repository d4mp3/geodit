from __future__ import annotations

import stat
from dataclasses import replace
from pathlib import Path
from zipfile import ZipInfo

import pytest
from click.testing import CliRunner
from shapely.geometry import Point

from geolint_cli.main import click_cli as cli
from geolint_core import ResourceBudget, TechnicalFailure, Verdict
from geolint_core._dataset import _CrsStatus
from geolint_core._dataset_artifact import read_dataset_artifact
from support import dataset_artifacts
from support.dataset_artifacts import Layer, geopackage, zip_archive
from support.validation import validate_through_core_and_cli


def _layer(name: str = "lines") -> Layer:
    return Layer(
        name,
        {"name": ["first"], "sequence": [1]},
        [Point(1, 2)],
        geometry_type="Point",
    )


@pytest.fixture
def shapefile_members(tmp_path: Path) -> dict[str, bytes]:
    return dataset_artifacts.shapefile_members(tmp_path / "shapefile-lines", _layer())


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


def test_public_validation_accepts_a_complete_shapefile_zip_without_crs(
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
) -> None:
    shapefile_members.pop("lines.prj")

    result = validate_through_core_and_cli(zip_archive(shapefile_members), valid_contract_bytes)

    assert result.verdict is Verdict.PASS
    assert result.provenance.dataset_artifact_format == "shapefile_zip"


@pytest.mark.parametrize(
    ("prj", "crs_status"),
    [
        pytest.param(None, _CrsStatus.MISSING, id="absent"),
        pytest.param(b"not a coordinate reference system", _CrsStatus.UNUSABLE, id="unusable"),
        pytest.param(b"", _CrsStatus.UNUSABLE, id="empty"),
    ],
)
def test_the_prj_sidecar_decides_the_crs_status(
    shapefile_members: dict[str, bytes], prj: bytes | None, crs_status: _CrsStatus
) -> None:
    if prj is None:
        del shapefile_members["lines.prj"]
    else:
        shapefile_members["lines.prj"] = prj

    dataset = read_dataset_artifact(
        zip_archive(shapefile_members), ResourceBudget.phase01_local_v1()
    )

    (layer,) = dataset.layers
    assert layer.geometry is not None
    assert (layer.geometry.crs, layer.geometry.crs_status) == (None, crs_status)


def test_public_validation_accepts_uppercase_shapefile_extensions(
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
) -> None:
    members = {
        f"{Path(name).stem}{Path(name).suffix.upper()}": content
        for name, content in shapefile_members.items()
    }

    result = validate_through_core_and_cli(zip_archive(members), valid_contract_bytes)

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
        validate_through_core_and_cli(zip_archive(shapefile_members), valid_contract_bytes)

    assert error.value.code == "dataset_artifact_unreadable"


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
        validate_through_core_and_cli(zip_archive(entries), valid_contract_bytes)

    assert error.value.code == "dataset_artifact_unreadable"


def test_public_validation_rejects_encrypted_members(
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
) -> None:
    package = _mark_zip_encrypted(zip_archive(shapefile_members))

    with pytest.raises(TechnicalFailure) as error:
        validate_through_core_and_cli(package, valid_contract_bytes)

    assert error.value.code == "dataset_artifact_unreadable"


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
        validate_through_core_and_cli(zip_archive(entries), valid_contract_bytes)

    assert error.value.code == "dataset_artifact_unreadable"


@pytest.mark.parametrize("removed_member", ["lines.shp", "lines.shx", "lines.dbf"])
def test_public_validation_rejects_incomplete_or_orphaned_shapefiles(
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
    removed_member: str,
) -> None:
    shapefile_members.pop(removed_member)

    with pytest.raises(TechnicalFailure) as error:
        validate_through_core_and_cli(zip_archive(shapefile_members), valid_contract_bytes)

    assert error.value.code == "dataset_artifact_unreadable"


def test_public_validation_rejects_ambiguous_layer_names(
    tmp_path: Path,
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
) -> None:
    duplicate_layer = dataset_artifacts.shapefile_members(
        tmp_path / "shapefile-other", _layer("other")
    )
    entries = list(shapefile_members.items()) + [
        (f"nested/lines{Path(name).suffix}", content) for name, content in duplicate_layer.items()
    ]

    with pytest.raises(TechnicalFailure) as error:
        validate_through_core_and_cli(zip_archive(entries), valid_contract_bytes)

    assert error.value.code == "dataset_artifact_unreadable"


def test_public_validation_rejects_ambiguous_field_names(
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
) -> None:
    dbf = bytearray(shapefile_members["lines.dbf"])
    dbf[64:75] = dbf[32:43]
    shapefile_members["lines.dbf"] = bytes(dbf)

    with pytest.raises(TechnicalFailure) as error:
        validate_through_core_and_cli(zip_archive(shapefile_members), valid_contract_bytes)

    assert error.value.code == "dataset_artifact_unreadable"


def test_public_validation_rejects_unsupported_archive_content(
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
) -> None:
    shapefile_members["notes.txt"] = b"not part of a Shapefile"

    with pytest.raises(TechnicalFailure) as error:
        validate_through_core_and_cli(zip_archive(shapefile_members), valid_contract_bytes)

    assert error.value.code == "dataset_artifact_unreadable"


@pytest.mark.parametrize(
    ("member_name", "corrupt_content"),
    [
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
        validate_through_core_and_cli(zip_archive(shapefile_members), valid_contract_bytes)

    assert error.value.code == "dataset_artifact_unreadable"


def test_public_validation_accepts_archive_limits_at_equality(
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
) -> None:
    package = zip_archive(shapefile_members)
    budget = replace(
        ResourceBudget.phase01_local_v1(),
        max_source_bytes=len(package),
        max_archive_entries=len(shapefile_members),
        max_archive_uncompressed_bytes=sum(map(len, shapefile_members.values())),
    )

    result = validate_through_core_and_cli(
        package,
        valid_contract_bytes,
        resource_budget=budget,
    )

    assert result.verdict is Verdict.PASS


@pytest.mark.parametrize(
    "limited_field",
    ["max_source_bytes", "max_archive_entries", "max_archive_uncompressed_bytes"],
)
def test_public_validation_rejects_archives_over_resource_limits(
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
    limited_field: str,
) -> None:
    package = zip_archive(shapefile_members)
    limits = {
        "max_source_bytes": len(package),
        "max_archive_entries": len(shapefile_members),
        "max_archive_uncompressed_bytes": sum(map(len, shapefile_members.values())),
    }
    budget = replace(
        ResourceBudget.phase01_local_v1(),
        **{limited_field: limits[limited_field] - 1},
    )

    with pytest.raises(TechnicalFailure) as error:
        validate_through_core_and_cli(
            package,
            valid_contract_bytes,
            resource_budget=budget,
        )

    assert error.value.code == "validation_work_limit_exceeded"


def test_public_validation_rejects_corrupt_zip_content(
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
) -> None:
    package = bytearray(zip_archive(shapefile_members))
    package[len(package) // 2] ^= 0xFF

    with pytest.raises(TechnicalFailure) as error:
        validate_through_core_and_cli(bytes(package), valid_contract_bytes)

    assert error.value.code == "dataset_artifact_unreadable"


def test_cli_detects_shapefile_zip_content_after_renaming(
    tmp_path: Path,
    shapefile_members: dict[str, bytes],
    valid_contract_bytes: bytes,
) -> None:
    dataset_artifact_path = tmp_path / "renamed.gpkg"
    contract_path = tmp_path / "contract.yml"
    dataset_artifact_path.write_bytes(zip_archive(shapefile_members))
    contract_path.write_bytes(valid_contract_bytes)

    result = CliRunner().invoke(
        cli,
        ["validate", str(dataset_artifact_path), "--contract", str(contract_path)],
    )

    assert result.exit_code == 0
    assert b'"dataset_artifact_format":"shapefile_zip"' in result.stdout_bytes
    assert result.stderr_bytes == b""


def test_cli_detects_geopackage_content_after_renaming(
    tmp_path: Path,
    valid_contract_bytes: bytes,
) -> None:
    source_path = tmp_path / "source.gpkg"
    dataset_artifact_path = tmp_path / "renamed.zip"
    contract_path = tmp_path / "contract.yml"
    geopackage(source_path, _layer())
    source_path.rename(dataset_artifact_path)
    contract_path.write_bytes(valid_contract_bytes)

    result = CliRunner().invoke(
        cli,
        ["validate", str(dataset_artifact_path), "--contract", str(contract_path)],
    )

    assert result.exit_code == 0
    assert b'"dataset_artifact_format":"geopackage"' in result.stdout_bytes
    assert result.stderr_bytes == b""
