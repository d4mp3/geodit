from __future__ import annotations

import json
import platform
import sys
from hashlib import sha256
from pathlib import Path

import numpy as np
import pyproj
import shapely

from geolint_core._dataset import _Dataset
from geolint_core._technical_failure import TechnicalFailure
from geolint_core._validation_contract import ValidationContract
from geolint_core._validation_result import ResultProvenance
from geolint_core._version import __version__


def build_result_provenance(
    validation_contract: ValidationContract, dataset: _Dataset
) -> ResultProvenance:
    try:
        engine_build_sha256, compatibility_manifest, compatibility_fingerprint = (
            _engine_compatibility()
        )
    except OSError as error:
        raise TechnicalFailure(
            "validation_engine_failed", "The validation engine build could not be identified."
        ) from error
    return ResultProvenance(
        delivery_package_sha256=dataset.content_sha256,
        validation_contract_sha256=validation_contract.content_sha256,
        engine_name="geolint_core",
        engine_version=__version__,
        engine_build_sha256=engine_build_sha256,
        compatibility_manifest=compatibility_manifest,
        compatibility_fingerprint=compatibility_fingerprint,
        details={
            "delivery_package_format": dataset.format,
            "validation_contract_schema_version": validation_contract.schema_version,
            "validation_contract_id": validation_contract.contract_id,
            "validation_contract_version": validation_contract.contract_version,
            "geometry_crs": validation_contract.expected_crs,
        },
    )


def _engine_compatibility() -> tuple[str, dict[str, object], str]:
    # The manifest names the whole native stack of the build, but only Dataset Artifact
    # reading needs GDAL loaded, so evaluating an in-memory Dataset defers it to here.
    import pyogrio

    build_content_sha256 = _build_content_sha256()
    manifest: dict[str, object] = {
        "engine": {
            "name": "geolint_core",
            "version": __version__,
            "build_content_sha256": build_content_sha256,
        },
        "python": {
            "implementation": platform.python_implementation(),
            "version": platform.python_version(),
        },
        "native_stack": {
            "numpy": np.__version__,
            "pyogrio": pyogrio.__version__,
            "gdal": ".".join(map(str, pyogrio.__gdal_version__)),
            "shapely": shapely.__version__,
            "geos": shapely.geos_version_string,
            "pyproj": pyproj.__version__,
            "proj": pyproj.proj_version_str,
        },
        "platform": {
            "os_family": platform.system(),
            "machine": platform.machine(),
            "byte_order": sys.byteorder,
        },
    }
    canonical_manifest = json.dumps(
        manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return build_content_sha256, manifest, sha256(canonical_manifest).hexdigest()


def _build_content_sha256() -> str:
    package_root = Path(__file__).parent
    digest = sha256()
    files = sorted(
        (
            path
            for path in package_root.rglob("*")
            if path.is_file()
            and not path.is_symlink()
            and "__pycache__" not in path.relative_to(package_root).parts
            and path.suffix not in {".pyc", ".pyo"}
        ),
        key=lambda path: path.relative_to(package_root).as_posix().encode("utf-8"),
    )
    for path in files:
        relative_name = path.relative_to(package_root).as_posix().encode("utf-8")
        content = path.read_bytes()
        digest.update(len(relative_name).to_bytes(8, "big"))
        digest.update(relative_name)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return f"sha256:{digest.hexdigest()}"
