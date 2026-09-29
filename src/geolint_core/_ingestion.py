from __future__ import annotations

import sqlite3
import stat
import zlib
from codecs import lookup
from collections.abc import Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
from enum import StrEnum
from io import BytesIO
from pathlib import Path, PurePosixPath
from re import fullmatch
from tempfile import TemporaryDirectory
from typing import Literal, cast
from zipfile import BadZipFile, LargeZipFile, ZipFile, ZipInfo

import numpy as np
import pyogrio
import pyogrio.raw
from numpy.typing import NDArray
from pyogrio.errors import DataLayerError, DataSourceError
from pyproj import CRS
from pyproj.exceptions import CRSError
from shapely import from_wkb, get_num_coordinates
from shapely.errors import ShapelyError
from shapely.geometry.base import BaseGeometry

from geolint_core import ResourceBudget, TechnicalFailure
from geolint_core._execution import _ExecutionGuard

# SQLite 3 magic header and offset 68 (Application ID per OGC 12-128r14).
# Fast byte checks reject invalid files before disk I/O or GDAL initialization.
_SQLITE_HEADER = b"SQLite format 3\x00"
_SQLITE_APPLICATION_ID_OFFSET = 68
_GEOPACKAGE_APPLICATION_IDS = frozenset({b"GP10", b"GP11", b"GPKG"})
_RESERVED_GEOPACKAGE_BINARY_FLAGS = 0b11000000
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
_PackageFormat = Literal["geopackage", "shapefile_zip"]


class _CrsStatus(StrEnum):
    MISSING = "missing"
    UNUSABLE = "unusable"
    USABLE = "usable"


@dataclass(frozen=True)
class _FieldSnapshot:
    name: str
    ogr_type: str
    ogr_subtype: str
    values: NDArray[np.generic]


@dataclass(frozen=True)
class _GeometryState:
    geometry_type: str | None
    srs_id: int | None
    is_null: bool
    is_empty: bool | None
    is_valid: bool | None
    has_z: bool | None
    has_m: bool | None


@dataclass(frozen=True)
class _GeometryColumnSnapshot:
    crs: str | None
    crs_status: _CrsStatus
    declared_type: str | None
    values: NDArray[np.object_]
    states: tuple[_GeometryState, ...]


@dataclass(frozen=True)
class _GeometryValues:
    values: NDArray[np.object_]
    srs_ids: tuple[int | None, ...]


@dataclass(frozen=True)
class _ShapefileLayerMember:
    archive_path: PurePosixPath
    crs_status: _CrsStatus


@dataclass(frozen=True)
class _LayerSnapshot:
    name: str
    fields: tuple[_FieldSnapshot, ...]
    feature_count: int
    geometry: _GeometryColumnSnapshot | None


@dataclass(frozen=True)
class _DeliverySnapshot:
    format: _PackageFormat
    layers: tuple[_LayerSnapshot, ...]


@dataclass
class _WorkloadConsumption:
    budget: ResourceBudget
    guard: _ExecutionGuard | None = None
    total_layers: int = 0
    total_features: int = 0
    total_coordinates: int = 0
    total_variable_width_bytes: int = 0

    def consume_layer(self, *, field_count: int, feature_count: int) -> None:
        if self.guard is not None:
            self.guard.check()
        self.total_layers += 1
        _enforce_limit(self.total_layers, self.budget.max_layers, "layer")
        _enforce_limit(field_count, self.budget.max_fields_per_layer, "fields per layer")
        _enforce_limit(feature_count, self.budget.max_features_per_layer, "features per layer")
        self.total_features += feature_count
        _enforce_limit(self.total_features, self.budget.max_total_features, "total features")

    def consume_coordinates(self, coordinate_count: int) -> None:
        if self.guard is not None:
            self.guard.check()
        _enforce_limit(
            coordinate_count,
            self.budget.max_coordinates_per_feature,
            "coordinates per feature",
        )
        self.total_coordinates += coordinate_count
        _enforce_limit(
            self.total_coordinates,
            self.budget.max_total_coordinates,
            "total coordinates",
        )

    def consume_variable_width_value(self, value_bytes: int) -> None:
        if self.guard is not None:
            self.guard.check()
        _enforce_limit(
            value_bytes,
            self.budget.max_variable_width_value_bytes,
            "bytes per variable-width value",
        )
        self.total_variable_width_bytes += value_bytes
        _enforce_limit(
            self.total_variable_width_bytes,
            self.budget.max_total_variable_width_bytes,
            "total variable-width bytes",
        )


def _enforce_limit(actual: int, limit: int, workload: str) -> None:
    if actual > limit:
        raise TechnicalFailure(
            "validation_work_limit_exceeded",
            f"Delivery Package exceeds the configured {workload} limit.",
        )


def ingest_delivery_package(
    source: bytes,
    resource_budget: ResourceBudget | None = None,
    *,
    guard: _ExecutionGuard | None = None,
) -> _DeliverySnapshot:
    """Load one complete Delivery Package snapshot or raise a Technical Failure."""

    budget = resource_budget or ResourceBudget.phase01_local_v1()
    if guard is not None:
        guard.check()
    _enforce_limit(len(source), budget.max_source_bytes, "source byte")
    if source.startswith(_SQLITE_HEADER):
        return _ingest_geopackage(source, budget, guard)
    if source.startswith(_ZIP_SIGNATURES):
        return _ingest_shapefile_zip(source, budget, guard)
    raise TechnicalFailure(
        "unsupported_delivery_package",
        "Delivery Package content is not a supported format.",
    )


def _ingest_geopackage(
    source: bytes,
    resource_budget: ResourceBudget,
    guard: _ExecutionGuard | None,
) -> _DeliverySnapshot:
    application_id_end = _SQLITE_APPLICATION_ID_OFFSET + 4
    if len(source) < application_id_end:
        raise TechnicalFailure(
            "delivery_package_unreadable",
            "GeoPackage Delivery Package could not be read completely.",
        )
    if source[_SQLITE_APPLICATION_ID_OFFSET:application_id_end] not in _GEOPACKAGE_APPLICATION_IDS:
        raise TechnicalFailure(
            "unsupported_delivery_package",
            "Delivery Package content is not a supported format.",
        )

    try:
        with TemporaryDirectory(prefix="geolint-") as temporary_directory:
            package_path = Path(temporary_directory, "delivery-package.gpkg")
            package_path.write_bytes(source)
            if guard is not None:
                guard.check()
            discovered_layers = pyogrio.list_layers(package_path)
            if guard is not None:
                guard.check()
            _enforce_limit(
                len(discovered_layers),
                resource_budget.max_layers,
                "layer",
            )
            layer_names = tuple(str(layer_metadata[0]) for layer_metadata in discovered_layers)
            layer_infos = _preflight_layer_infos(
                tuple((package_path, layer_name) for layer_name in layer_names),
                resource_budget,
                guard,
            )
            consumption = _WorkloadConsumption(resource_budget, guard)
            layers = tuple(
                _read_layer(
                    package_path,
                    layer_name,
                    package_format="geopackage",
                    layer_info=layer_info,
                    consumption=consumption,
                )
                for layer_name, layer_info in zip(layer_names, layer_infos, strict=True)
            )
    except (
        DataLayerError,
        DataSourceError,
        OSError,
        ShapelyError,
        sqlite3.Error,
    ) as error:
        raise TechnicalFailure(
            "delivery_package_unreadable",
            "GeoPackage Delivery Package could not be read completely.",
        ) from error

    return _DeliverySnapshot(format="geopackage", layers=layers)


def _ingest_shapefile_zip(
    source: bytes,
    resource_budget: ResourceBudget,
    guard: _ExecutionGuard | None,
) -> _DeliverySnapshot:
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
                layer_infos = _preflight_layer_infos(
                    tuple((path, layer_name) for path, layer_name, _ in layer_sources),
                    resource_budget,
                    guard,
                )
                consumption = _WorkloadConsumption(resource_budget, guard)
                layers = tuple(
                    _read_layer(
                        package_path,
                        layer_name,
                        package_format="shapefile_zip",
                        layer_info=layer_info,
                        consumption=consumption,
                        declared_crs_status=declared_crs_status,
                    )
                    for (package_path, layer_name, declared_crs_status), layer_info in zip(
                        layer_sources,
                        layer_infos,
                        strict=True,
                    )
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

    return _DeliverySnapshot(format="shapefile_zip", layers=layers)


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
    _enforce_limit(
        len(members),
        resource_budget.max_archive_entries,
        "archive entry",
    )
    _enforce_limit(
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
        _enforce_limit(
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
    _enforce_limit(len(sorted_layers), resource_budget.max_layers, "layer")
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
                _enforce_limit(
                    expanded_bytes,
                    resource_budget.max_expanded_archive_bytes,
                    "expanded archive byte",
                )
                target_file.write(chunk)


def _preflight_layer_infos(
    layer_sources: tuple[tuple[Path, str], ...],
    resource_budget: ResourceBudget,
    guard: _ExecutionGuard | None = None,
) -> tuple[Mapping[str, object], ...]:
    layer_infos: list[Mapping[str, object]] = []
    total_features = 0
    for package_path, layer_name in layer_sources:
        if guard is not None:
            guard.check()
        layer_info = cast(
            Mapping[str, object],
            pyogrio.read_info(package_path, layer=layer_name),
        )
        if guard is not None:
            guard.check()
        fields = cast(Sequence[object], layer_info["fields"])
        feature_count = layer_info.get("features")
        _enforce_limit(
            len(fields),
            resource_budget.max_fields_per_layer,
            "fields per layer",
        )
        if isinstance(feature_count, int) and not isinstance(feature_count, bool):
            _enforce_limit(
                feature_count,
                resource_budget.max_features_per_layer,
                "features per layer",
            )
            total_features += feature_count
            _enforce_limit(
                total_features,
                resource_budget.max_total_features,
                "total features",
            )
        layer_infos.append(layer_info)
    return tuple(layer_infos)


def _read_layer(
    package_path: Path,
    layer_name: str,
    *,
    package_format: _PackageFormat,
    layer_info: Mapping[str, object],
    consumption: _WorkloadConsumption,
    declared_crs_status: _CrsStatus | None = None,
) -> _LayerSnapshot:
    metadata_value, fids_value, geometry_value, field_data_value = pyogrio.raw.read(
        package_path,
        layer=layer_name,
        return_fids=True,
    )
    if consumption.guard is not None:
        consumption.guard.check()
    metadata = cast(Mapping[str, object], metadata_value)
    field_names = cast(Sequence[object], metadata["fields"])
    field_types = cast(Sequence[object], metadata["ogr_types"])
    field_subtypes = cast(Sequence[object], metadata["ogr_subtypes"])
    field_data = cast(Sequence[NDArray[np.generic]], field_data_value)
    fids = cast(NDArray[np.generic], fids_value)
    consumption.consume_layer(field_count=len(field_names), feature_count=len(fids))
    normalized_field_names = [str(field_name).casefold() for field_name in field_names]
    if len(normalized_field_names) != len(set(normalized_field_names)):
        raise DataLayerError("Layer field names are ambiguous.")
    fields: list[_FieldSnapshot] = []
    for field_name, field_type, field_subtype, values in zip(
        field_names,
        field_types,
        field_subtypes,
        field_data,
        strict=True,
    ):
        if consumption.guard is not None:
            consumption.guard.check()
        _consume_variable_width_values(values, str(field_type), consumption)
        # Mark NumPy buffer read-only to preserve immutable snapshot semantics.
        values.setflags(write=False)
        fields.append(
            _FieldSnapshot(
                name=str(field_name),
                ogr_type=str(field_type),
                ogr_subtype=str(field_subtype),
                values=values,
            )
        )

    if package_format == "geopackage":
        geometry_values = _read_geopackage_geometry_values(
            package_path,
            layer_name,
            layer_info,
            fids,
            geometry_value,
            consumption.guard,
        )
    else:
        geometry_values = _read_shapefile_geometry_values(geometry_value, consumption.guard)
    return _LayerSnapshot(
        name=layer_name,
        fields=tuple(fields),
        feature_count=len(fids),
        geometry=_geometry_snapshot(
            metadata,
            geometry_values,
            consumption,
            declared_crs_status=declared_crs_status,
        ),
    )


def _consume_variable_width_values(
    values: NDArray[np.generic],
    ogr_type: str,
    consumption: _WorkloadConsumption,
) -> None:
    if ogr_type not in {"OFTString", "OFTWideString", "OFTBinary"}:
        return
    for value in values:
        if value is None:
            continue
        if isinstance(value, str):
            value_bytes = len(value.encode("utf-8"))
        elif isinstance(value, bytes | bytearray | memoryview):
            value_bytes = len(value)
        else:
            raise DataLayerError("Variable-width field value has an invalid representation.")
        consumption.consume_variable_width_value(value_bytes)


def _read_shapefile_geometry_values(
    geometry_value: object, guard: _ExecutionGuard | None
) -> _GeometryValues | None:
    if geometry_value is None:
        return None
    values = cast(NDArray[np.object_], geometry_value)
    srs_ids: list[int | None] = []
    for _ in values:
        if guard is not None:
            guard.check()
        srs_ids.append(None)
    return _GeometryValues(
        values=values,
        srs_ids=tuple(srs_ids),
    )


def _read_geopackage_geometry_values(
    package_path: Path,
    layer_name: str,
    layer_info: Mapping[str, object],
    fids: NDArray[np.generic],
    ogr_geometry_value: object,
    guard: _ExecutionGuard | None,
) -> _GeometryValues | None:
    if ogr_geometry_value is None:
        return None

    fid_column = layer_info.get("fid_column")
    geometry_column = layer_info.get("geometry_name")
    if not isinstance(fid_column, str) or not isinstance(geometry_column, str):
        raise DataLayerError("GeoPackage layer metadata is incomplete.")

    query = (
        f"SELECT {_quote_identifier(fid_column)}, {_quote_identifier(geometry_column)} "
        f"FROM {_quote_identifier(layer_name)}"
    )
    with closing(sqlite3.connect(package_path)) as connection:
        registered_srs_rows = connection.execute(
            "SELECT srs_id FROM gpkg_geometry_columns WHERE table_name = ? AND column_name = ?",
            (layer_name, geometry_column),
        ).fetchall()
        if len(registered_srs_rows) != 1:
            raise DataLayerError("GeoPackage geometry metadata is incomplete or ambiguous.")
        registered_srs_id = int(registered_srs_rows[0][0])
        source_geometry_by_fid: dict[int, tuple[bytes | None, int | None]] = {}
        for fid, value in connection.execute(query):
            if guard is not None:
                guard.check()
            source_geometry_by_fid[int(fid)] = _extract_geopackage_geometry(value)
    try:
        ordered_geometries = []
        for fid in fids:
            if guard is not None:
                guard.check()
            ordered_geometries.append(source_geometry_by_fid[int(fid)])
    except (KeyError, TypeError, ValueError) as error:
        raise DataLayerError("GeoPackage feature order could not be reconstructed.") from error
    if any(
        geometry[1] is not None and geometry[1] != registered_srs_id
        for geometry in ordered_geometries
    ):
        raise DataLayerError("GeoPackage geometry SRS identifier is inconsistent.")
    return _GeometryValues(
        values=np.asarray([geometry[0] for geometry in ordered_geometries], dtype=object),
        srs_ids=tuple(geometry[1] for geometry in ordered_geometries),
    )


def _quote_identifier(identifier: str) -> str:
    quote = chr(34)
    return quote + identifier.replace(quote, quote * 2) + quote


def _extract_geopackage_geometry(
    value: object,
) -> tuple[bytes | None, int | None]:
    # OGC GeoPackage Standard (clause 2.1.3): Binary geometry header parsing.
    # [0..1] 'GP', [2] version 0, [3] flags (bit 0: endianness, bits 1..3: envelope size).
    # [4..7] 32-bit SRS ID, followed by optional envelope coords (8 bytes each), then WKB.
    if value is None:
        return None, None
    if not isinstance(value, bytes):
        raise DataLayerError("GeoPackage geometry value is not binary.")
    if len(value) < 8 or value[:2] != b"GP" or value[2] != 0:
        raise DataLayerError("GeoPackage geometry header is invalid.")

    flags = value[3]
    if flags & _RESERVED_GEOPACKAGE_BINARY_FLAGS:
        raise DataLayerError("GeoPackage geometry flags are invalid.")
    srs_id = int.from_bytes(
        value[4:8],
        byteorder="little" if flags & 1 else "big",
        signed=True,
    )
    # Bits 1..3 encode the envelope indicator per OGC Table 6 (0=none, 1=2D [4 coords],
    # 2/3=3D [6 coords], 4=4D [8 coords]). Indicators 5..7 are undefined/invalid.
    envelope_indicator = (flags >> 1) & 0b111
    envelope_coordinate_count = {0: 0, 1: 4, 2: 6, 3: 6, 4: 8}.get(envelope_indicator)
    if envelope_coordinate_count is None:
        raise DataLayerError("GeoPackage geometry envelope is invalid.")
    wkb_offset = 8 + envelope_coordinate_count * 8
    if len(value) <= wkb_offset:
        raise DataLayerError("GeoPackage geometry payload is incomplete.")
    return value[wkb_offset:], srs_id


def _geometry_snapshot(
    metadata: Mapping[str, object],
    geometry_value: _GeometryValues | None,
    consumption: _WorkloadConsumption,
    *,
    declared_crs_status: _CrsStatus | None,
) -> _GeometryColumnSnapshot | None:
    if geometry_value is None:
        return None

    values = geometry_value.values
    states = tuple(
        _geometry_state(value, srs_id, consumption)
        for value, srs_id in zip(values, geometry_value.srs_ids, strict=True)
    )
    values.setflags(write=False)
    crs_value = metadata.get("crs")
    declared_type_value = metadata.get("geometry_type")
    if declared_crs_status is _CrsStatus.UNUSABLE:
        crs_status = _CrsStatus.UNUSABLE
    elif crs_value is None:
        crs_status = (
            _CrsStatus.UNUSABLE if declared_crs_status is _CrsStatus.USABLE else _CrsStatus.MISSING
        )
    else:
        crs_status = _CrsStatus.USABLE
    return _GeometryColumnSnapshot(
        crs=None if crs_value is None else str(crs_value),
        crs_status=crs_status,
        declared_type=None if declared_type_value is None else str(declared_type_value),
        values=values,
        states=states,
    )


def _geometry_state(
    value: object,
    srs_id: int | None,
    consumption: _WorkloadConsumption,
) -> _GeometryState:
    if consumption.guard is not None:
        consumption.guard.check()
    if value is None:
        return _GeometryState(
            geometry_type=None,
            srs_id=None,
            is_null=True,
            is_empty=None,
            is_valid=None,
            has_z=None,
            has_m=None,
        )

    geometry = cast(BaseGeometry, from_wkb(value))
    consumption.consume_coordinates(int(get_num_coordinates(geometry)))
    return _GeometryState(
        geometry_type=geometry.geom_type,
        srs_id=srs_id,
        is_null=False,
        is_empty=bool(geometry.is_empty),
        is_valid=bool(geometry.is_valid),
        has_z=bool(geometry.has_z),
        has_m=bool(geometry.has_m),
    )
