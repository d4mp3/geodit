from __future__ import annotations

import stat
import zlib
from codecs import lookup
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path, PurePosixPath
from re import fullmatch
from zipfile import BadZipFile, LargeZipFile, ZipFile, ZipInfo

from pyproj import CRS
from pyproj.exceptions import CRSError

from geolint_core._dataset import _DatasetArtifactReadingError
from geolint_core._dataset_artifact._adapter import (
    _CrsDeclaration,
    _CrsEvidence,
    _DeclaredCounts,
    _RawColumns,
    _RawGeometry,
)
from geolint_core._dataset_artifact._ogr import (
    OGR_READING_ERRORS,
    LatestOgrLayerRead,
    ogr_declared_counts,
    read_ogr_layer_info,
    reading_errors_translated,
    temporary_directory,
)
from geolint_core._metering import _Meter

_ZIP_SIGNATURES = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
_READING_ERRORS: tuple[type[Exception], ...] = (
    *OGR_READING_ERRORS,
    BadZipFile,
    EOFError,
    LargeZipFile,
    NotImplementedError,
    OSError,
    RuntimeError,
    zlib.error,
)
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
    crs_declaration: _CrsDeclaration


class _ShapefileZipAdapter:
    @property
    def format(self) -> str:
        return "shapefile_zip"

    @property
    def name(self) -> str:
        return "Shapefile ZIP"

    def recognizes(self, source: bytes) -> bool:
        return source.startswith(_ZIP_SIGNATURES)

    @contextmanager
    def open(self, source: bytes, meter: _Meter) -> Iterator[_OpenedShapefileZip]:
        with reading_errors_translated(_READING_ERRORS):
            archive = ZipFile(BytesIO(source))
        with archive:
            with reading_errors_translated(_READING_ERRORS):
                layer_members = _validate_shapefile_archive(archive, meter)
            with temporary_directory(_READING_ERRORS) as directory:
                yield _OpenedShapefileZip(archive, layer_members, directory, meter)


class _OpenedShapefileZip:
    def __init__(
        self,
        archive: ZipFile,
        layer_members: tuple[_ShapefileLayerMember, ...],
        extraction_root: Path,
        meter: _Meter,
    ) -> None:
        self._archive = archive
        self._members = {member.archive_path.stem: member for member in layer_members}
        self._extraction_root = extraction_root
        self._meter = meter
        self._extracted = False
        self._latest_read = LatestOgrLayerRead()

    def layer_names(self) -> Sequence[str]:
        return tuple(self._members)

    def declared_counts(self, layer_name: str) -> _DeclaredCounts:
        with reading_errors_translated(_READING_ERRORS):
            # The archive is checked and expanded only once the Layer count is within its
            # limit, and before any Layer declares its counts.
            if not self._extracted:
                if self._archive.testzip() is not None:
                    raise BadZipFile("Archive member CRC is invalid.")
                _extract_archive(self._archive, self._extraction_root, self._meter)
                self._extracted = True
            return ogr_declared_counts(read_ogr_layer_info(self._path(layer_name), layer_name))

    def read_columns(self, layer_name: str) -> _RawColumns:
        with reading_errors_translated(_READING_ERRORS):
            return self._latest_read.read(self._path(layer_name), layer_name).columns

    def read_geometry(self, layer_name: str) -> _RawGeometry | None:
        layer_read = self._latest_read.of(layer_name)
        if layer_read.geometry is None:
            return None
        return _RawGeometry(
            wkb=layer_read.geometry,
            crs=_CrsEvidence(
                declaration=self._members[layer_name].crs_declaration,
                crs=layer_read.crs,
            ),
        )

    def _path(self, layer_name: str) -> Path:
        return self._extraction_root.joinpath(*self._members[layer_name].archive_path.parts)


def _validate_shapefile_archive(
    archive: ZipFile, meter: _Meter
) -> tuple[_ShapefileLayerMember, ...]:
    members = archive.infolist()
    if not members:
        raise _DatasetArtifactReadingError("Shapefile ZIP has no archive entries.")
    meter.charge_archive(
        entries=len(members),
        expanded_bytes=sum(member.file_size for member in members),
    )

    seen_paths: set[str] = set()
    seen_casefolded_paths: set[str] = set()
    component_sets: dict[PurePosixPath, set[str]] = {}
    shapefile_paths: dict[PurePosixPath, PurePosixPath] = {}
    unusable_prj_stems: set[PurePosixPath] = set()
    for member in members:
        meter.charge_work()
        path = _validated_member_path(member)
        path_text = path.as_posix()
        casefolded_path = path_text.casefold()
        if path_text in seen_paths or casefolded_path in seen_casefolded_paths:
            raise _DatasetArtifactReadingError(
                "Shapefile ZIP contains duplicate or case-colliding member paths."
            )
        seen_paths.add(path_text)
        seen_casefolded_paths.add(casefolded_path)
        if member.is_dir():
            continue
        extension = path.suffix.lower()
        if extension not in _SHAPEFILE_EXTENSIONS:
            raise _DatasetArtifactReadingError(
                "Shapefile ZIP contains unsupported archive content."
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
        meter.charge_work()
        if not _REQUIRED_SHAPEFILE_EXTENSIONS.issubset(extensions):
            raise _DatasetArtifactReadingError(
                "Shapefile ZIP contains incomplete or orphaned Shapefile components."
            )
        layer_name = stem.name
        if not layer_name or layer_name.casefold() in seen_layer_names:
            raise _DatasetArtifactReadingError("Shapefile ZIP contains ambiguous layer names.")
        seen_layer_names.add(layer_name.casefold())
        if stem in unusable_prj_stems:
            crs_declaration = _CrsDeclaration.UNUSABLE
        elif ".prj" in extensions:
            crs_declaration = _CrsDeclaration.DECLARED
        else:
            crs_declaration = _CrsDeclaration.ABSENT
        layer_members.append(
            _ShapefileLayerMember(
                archive_path=shapefile_paths[stem],
                crs_declaration=crs_declaration,
            )
        )

    if not layer_members:
        raise _DatasetArtifactReadingError("Shapefile ZIP does not contain a complete Shapefile.")
    return tuple(
        sorted(
            layer_members,
            key=lambda member: member.archive_path.as_posix().encode("utf-8"),
        )
    )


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
        raise _DatasetArtifactReadingError("Shapefile ZIP contains ambiguous field names.")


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
        raise _DatasetArtifactReadingError("Shapefile ZIP contains an unsafe archive member.")
    return path


def _extract_archive(archive: ZipFile, extraction_root: Path, meter: _Meter) -> None:
    # ZipFile never yields more than a member's declared size, so the declared expanded
    # bytes charged with the archive already bound what extraction writes.
    for member in archive.infolist():
        meter.charge_work()
        relative_path = PurePosixPath(member.filename)
        target = extraction_root.joinpath(*relative_path.parts)
        if member.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(member) as source_file, target.open("wb") as target_file:
            while chunk := source_file.read(1024 * 1024):
                meter.charge_work()
                target_file.write(chunk)


ADAPTER = _ShapefileZipAdapter()
