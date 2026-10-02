from __future__ import annotations

import stat
import zlib
from codecs import lookup
from dataclasses import dataclass, replace
from functools import partial
from io import BytesIO
from pathlib import Path, PurePosixPath
from re import fullmatch
from tempfile import TemporaryDirectory
from typing import cast
from zipfile import BadZipFile, LargeZipFile, ZipFile, ZipInfo

import numpy as np
from numpy.typing import NDArray
from pyogrio.errors import DataLayerError, DataSourceError
from pyproj import CRS
from pyproj.exceptions import CRSError
from shapely.errors import ShapelyError

from geolint_core import ResourceBudget, TechnicalFailure
from geolint_core._dataset import _CrsStatus, _LayerSnapshot
from geolint_core._dataset_artifact._adapter import _DatasetArtifactAdapter
from geolint_core._dataset_artifact._ogr import (
    _GeometryValues,
    preflight_layer_infos,
    read_layer,
)
from geolint_core._dataset_artifact._workload import _WorkloadConsumption, enforce_limit
from geolint_core._execution import _ExecutionGuard

_ZIP_SIGNATURES = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
_SHAPEFILE_EXTENSIONS = frozenset({".shp", ".shx", ".dbf", ".prj", ".cpg"})
_REQUIRED_SHAPEFILE_EXTENSIONS = frozenset({".shp", ".shx", ".dbf"})
_NAMED_DBF_ENCODINGS = frozenset(
    {
        "ascii",
        "big5",
        "big5hkscs",
        "gb18030",
        "gb2312",
        "gbk",
        "hz",
        "johab",
        "koi8-r",
        "koi8-u",
        "latin-1",
        "latin1",
        "shift-jis",
        "sjis",
        "tis-620",
        "us-ascii",
        "utf-8",
        "utf8",
    }
)


@dataclass(frozen=True)
class _ShapefileLayerMember:
    archive_path: PurePosixPath
    crs_status: _CrsStatus


def _recognizes(source: bytes) -> bool:
    return source.startswith(_ZIP_SIGNATURES)


def _read(
    source: bytes,
    resource_budget: ResourceBudget,
    guard: _ExecutionGuard | None,
) -> tuple[_LayerSnapshot, ...]:
    try:
        with ZipFile(BytesIO(source)) as archive:
            layer_members = _validate_shapefile_archive(archive, resource_budget, guard)
            if guard is not None:
                guard.check()
            if archive.testzip() is not None:
                raise BadZipFile("Archive member CRC is invalid.")
            if guard is not None:
                guard.check()
            with TemporaryDirectory(prefix="geolint-") as temporary_directory:
                extraction_root = Path(temporary_directory)
                _extract_archive(archive, extraction_root, resource_budget, guard)
                layer_sources = tuple(
                    (
                        extraction_root / member.archive_path,
                        member.archive_path.stem,
                        member.crs_status,
                    )
                    for member in layer_members
                )
                # Only the limit checks matter: Shapefile geometry needs no layer metadata.
                preflight_layer_infos(
                    tuple((path, layer_name) for path, layer_name, _ in layer_sources),
                    resource_budget,
                    guard,
                )
                consumption = _WorkloadConsumption(resource_budget, guard)
                return tuple(
                    _with_declared_crs_status(
                        read_layer(
                            package_path,
                            layer_name,
                            consumption=consumption,
                            read_geometry_values=partial(_read_geometry_values, guard=guard),
                        ),
                        declared_crs_status,
                    )
                    for package_path, layer_name, declared_crs_status in layer_sources
                )
    except TechnicalFailure:
        raise
    except (
        BadZipFile,
        DataLayerError,
        DataSourceError,
        EOFError,
        LargeZipFile,
        NotImplementedError,
        OSError,
        RuntimeError,
        ShapelyError,
        zlib.error,
    ) as error:
        raise TechnicalFailure(
            "delivery_package_unreadable",
            "Shapefile ZIP Delivery Package could not be read completely.",
        ) from error


def _validate_shapefile_archive(
    archive: ZipFile,
    resource_budget: ResourceBudget,
    guard: _ExecutionGuard | None = None,
) -> tuple[_ShapefileLayerMember, ...]:
    members = archive.infolist()
    if not members:
        raise TechnicalFailure(
            "delivery_package_unreadable",
            "Shapefile ZIP has no archive entries.",
        )
    enforce_limit(
        len(members),
        resource_budget.max_archive_entries,
        "archive entry",
    )
    enforce_limit(
        sum(member.file_size for member in members),
        resource_budget.max_expanded_archive_bytes,
        "expanded archive byte",
    )

    seen_paths: set[str] = set()
    seen_casefolded_paths: set[str] = set()
    component_sets: dict[PurePosixPath, set[str]] = {}
    shapefile_paths: dict[PurePosixPath, PurePosixPath] = {}
    unusable_prj_stems: set[PurePosixPath] = set()
    for entry_count, member in enumerate(members, start=1):
        if guard is not None:
            guard.check()
        enforce_limit(
            entry_count,
            resource_budget.max_archive_entries,
            "archive entry",
        )
        path = _validated_member_path(member)
        path_text = path.as_posix()
        casefolded_path = path_text.casefold()
        if path_text in seen_paths or casefolded_path in seen_casefolded_paths:
            raise TechnicalFailure(
                "delivery_package_unreadable",
                "Shapefile ZIP contains duplicate or case-colliding member paths.",
            )
        seen_paths.add(path_text)
        seen_casefolded_paths.add(casefolded_path)
        if member.is_dir():
            continue
        extension = path.suffix.lower()
        if extension not in _SHAPEFILE_EXTENSIONS:
            raise TechnicalFailure(
                "delivery_package_unreadable",
                "Shapefile ZIP contains unsupported archive content.",
            )
        component_sets.setdefault(path.with_suffix(""), set()).add(extension)
        if extension == ".shp":
            shapefile_paths[path.with_suffix("")] = path
        if extension == ".dbf":
            _validate_dbf_field_names(archive.read(member))
        elif extension == ".prj" and not _is_usable_prj(archive.read(member)):
            unusable_prj_stems.add(path.with_suffix(""))
        elif extension == ".cpg":
            _validate_cpg(archive.read(member))

    layer_members: list[_ShapefileLayerMember] = []
    seen_layer_names: set[str] = set()
    for stem, extensions in component_sets.items():
        if guard is not None:
            guard.check()
        if not _REQUIRED_SHAPEFILE_EXTENSIONS.issubset(extensions):
            raise TechnicalFailure(
                "delivery_package_unreadable",
                "Shapefile ZIP contains incomplete or orphaned Shapefile components.",
            )
        layer_name = stem.name
        if not layer_name or layer_name.casefold() in seen_layer_names:
            raise TechnicalFailure(
                "delivery_package_unreadable",
                "Shapefile ZIP contains ambiguous layer names.",
            )
        seen_layer_names.add(layer_name.casefold())
        if stem in unusable_prj_stems:
            crs_status = _CrsStatus.UNUSABLE
        elif ".prj" in extensions:
            crs_status = _CrsStatus.USABLE
        else:
            crs_status = _CrsStatus.MISSING
        layer_members.append(
            _ShapefileLayerMember(
                archive_path=shapefile_paths[stem],
                crs_status=crs_status,
            )
        )

    if not layer_members:
        raise TechnicalFailure(
            "delivery_package_unreadable",
            "Shapefile ZIP does not contain a complete Shapefile.",
        )
    sorted_layers = tuple(
        sorted(
            layer_members,
            key=lambda member: member.archive_path.as_posix().encode("utf-8"),
        )
    )
    enforce_limit(len(sorted_layers), resource_budget.max_layers, "layer")
    return sorted_layers


def _validate_dbf_field_names(source: bytes) -> None:
    if len(source) < 33:
        raise BadZipFile("Shapefile DBF header is incomplete.")
    header_length = int.from_bytes(source[8:10], "little")
    if (
        header_length > len(source)
        or header_length < 33
        or (header_length - 33) % 32 != 0
        or source[header_length - 1] != 0x0D
    ):
        raise BadZipFile("Shapefile DBF header is invalid.")
    names = [
        source[offset : offset + 11].split(b"\x00", 1)[0]
        for offset in range(32, header_length - 1, 32)
    ]
    normalized_names = [name.lower() for name in names]
    if any(not name for name in names) or len(normalized_names) != len(set(normalized_names)):
        raise TechnicalFailure(
            "delivery_package_unreadable",
            "Shapefile ZIP contains ambiguous field names.",
        )


def _is_usable_prj(source: bytes) -> bool:
    try:
        crs_wkt = source.decode("utf-8-sig").strip()
        if not crs_wkt:
            raise CRSError("Empty CRS definition.")
        CRS.from_wkt(crs_wkt)
    except CRSError, UnicodeDecodeError:
        return False
    return True


def _validate_cpg(source: bytes) -> None:
    try:
        encoding = source.decode("ascii").strip()
        if not encoding or any(character.isspace() for character in encoding):
            raise LookupError("Invalid encoding name.")
        normalized_encoding = encoding.lower().replace("_", "-")
        if encoding.isdecimal():
            lookup_name = f"cp{encoding}"
        elif normalized_encoding in _NAMED_DBF_ENCODINGS or fullmatch(
            r"(?:cp|ibm)\d+|windows-\d+|iso-?8859-?\d+|"
            r"(?:euc|iso2022|mac)-[a-z0-9-]+|shift-jis-[a-z0-9-]+",
            normalized_encoding,
        ):
            lookup_name = normalized_encoding
        else:
            raise LookupError("Encoding is not a DBF character set.")
        codec = lookup(lookup_name)
        decoded_value, _ = codec.decode(b"", "strict")
        if not isinstance(decoded_value, str):
            raise LookupError("Codec does not decode bytes to text.")
    except (LookupError, TypeError, UnicodeDecodeError) as error:
        raise BadZipFile("Shapefile CPG content is invalid.") from error


def _validated_member_path(member: ZipInfo) -> PurePosixPath:
    name = member.filename
    path = PurePosixPath(name)
    mode = member.external_attr >> 16
    file_type = stat.S_IFMT(mode)
    if (
        not name
        or "\\" in name
        or path.is_absolute()
        or any(part in {"", ".", ".."} for part in path.parts)
        or (path.parts and ":" in path.parts[0])
        or member.flag_bits & 0x1
        or (member.create_system == 3 and file_type not in {0, stat.S_IFREG, stat.S_IFDIR})
    ):
        raise TechnicalFailure(
            "delivery_package_unreadable",
            "Shapefile ZIP contains an unsafe archive member.",
        )
    return path


def _extract_archive(
    archive: ZipFile,
    extraction_root: Path,
    resource_budget: ResourceBudget,
    guard: _ExecutionGuard | None = None,
) -> None:
    expanded_bytes = 0
    for member in archive.infolist():
        if guard is not None:
            guard.check()
        relative_path = PurePosixPath(member.filename)
        target = extraction_root.joinpath(*relative_path.parts)
        if member.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(member) as source_file, target.open("wb") as target_file:
            while chunk := source_file.read(1024 * 1024):
                if guard is not None:
                    guard.check()
                expanded_bytes += len(chunk)
                enforce_limit(
                    expanded_bytes,
                    resource_budget.max_expanded_archive_bytes,
                    "expanded archive byte",
                )
                target_file.write(chunk)


def _with_declared_crs_status(layer: _LayerSnapshot, declared: _CrsStatus) -> _LayerSnapshot:
    geometry = layer.geometry
    if geometry is None or declared is _CrsStatus.MISSING:
        return layer
    # A .prj that pyproj accepts can still yield no OGR CRS; the CRS is then unusable,
    # not missing.
    if declared is _CrsStatus.UNUSABLE or geometry.crs is None:
        return replace(layer, geometry=replace(geometry, crs_status=_CrsStatus.UNUSABLE))
    return layer


def _read_geometry_values(
    fids: NDArray[np.generic],
    ogr_geometry_value: object,
    *,
    guard: _ExecutionGuard | None,
) -> _GeometryValues | None:
    if ogr_geometry_value is None:
        return None
    values = cast(NDArray[np.object_], ogr_geometry_value)
    srs_ids: list[int | None] = []
    for _ in values:
        if guard is not None:
            guard.check()
        srs_ids.append(None)
    return _GeometryValues(
        values=values,
        srs_ids=tuple(srs_ids),
    )


ADAPTER = _DatasetArtifactAdapter(format="shapefile_zip", recognizes=_recognizes, read=_read)
