from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pyogrio
import pyogrio.raw
import pytest
from shapely import STRtree, to_wkb
from shapely.geometry import LineString, Point

from geolint_core import (
    ExecutionControl,
    ResourceBudget,
    ValidationResult,
    serialize_validation_result_json,
    validate_delivery_package,
    write_findings_geopackage,
)
from gpkg_inspector import inspect_findings

_CORPUS = Path(__file__).parent / "conformance" / "v1"


def _validate(package: bytes, contract: bytes, pairs: int = 10) -> ValidationResult:
    return validate_delivery_package(
        package,
        contract,
        resource_budget=replace(
            ResourceBudget.phase01_local_v1(),
            max_spatial_candidate_pairs_per_rule=pairs,
            max_total_spatial_candidate_pairs=pairs,
        ),
        execution_control=ExecutionControl(60),
    )


@pytest.mark.parametrize("order", ["reverse", "rotate"])
def test_native_candidate_permutations_preserve_findings_and_smallest_index_ties(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, order: str
) -> None:
    path = tmp_path / "ties.gpkg"
    for layer, geometries, field in (
        ("lines", [LineString([(0, 0), (10, 0)]), LineString([(1, 1), (9, 1)])], "line_id"),
        ("points", [None, Point(0, 6), Point(0, -6)], "point_id"),
    ):
        pyogrio.raw.write(
            path,
            np.asarray([to_wkb(g) if g is not None else None for g in geometries], dtype=object),
            [np.asarray([str(index) for index in range(len(geometries))], dtype=object)],
            [field],
            layer=layer,
            driver="GPKG",
            geometry_type="Unknown",
            crs="EPSG:2180",
            append=path.exists(),
            layer_options={"SPATIAL_INDEX": "NO"},
        )
    package = path.read_bytes()
    contract = (_CORPUS / "contracts" / "reference.yml").read_bytes()
    reference = _validate(package, contract, pairs=6)
    near = [f for f in reference.findings if f.rule_id == "endpoints_near_points"]
    assert len(near) == 4
    assert all(f.details["nearest_target_feature_ref"] == {"index": 1} for f in near)
    assert next(f for f in near if f.details["endpoint"] == (0, 0)).details["distance_m"] == 6
    assert any(f.rule_id == "points_geometry_not_empty" for f in reference.findings)

    original_nearest = STRtree.query_nearest
    changed = False

    def permuted_nearest(tree: STRtree, *args: Any, **kwargs: Any) -> Any:
        nonlocal changed
        matches, distances = original_nearest(tree, *args, **kwargs)
        positions = np.arange(len(distances))
        positions = positions[::-1] if order == "reverse" else np.roll(positions, 1)
        reordered = matches[:, positions]
        changed |= not np.array_equal(matches, reordered)
        return reordered, distances[positions]

    monkeypatch.setattr(STRtree, "query_nearest", permuted_nearest)
    perturbed = _validate(package, contract, pairs=6)
    assert changed, "The diagnostic boundary must actually change native candidate order"
    assert perturbed == reference
    assert serialize_validation_result_json(perturbed) == serialize_validation_result_json(
        reference
    )
    first, second = tmp_path / "reference.gpkg", tmp_path / "permuted.gpkg"
    write_findings_geopackage(reference, first)
    write_findings_geopackage(perturbed, second)
    assert inspect_findings(first) == inspect_findings(second)


@pytest.mark.parametrize("package_name", ["baseline.zip", "invalid_line.gpkg"])
def test_temporary_paths_and_native_layer_enumeration_preserve_completed_results(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, package_name: str
) -> None:
    package = (_CORPUS / "packages" / package_name).read_bytes()
    contract = (_CORPUS / "contracts" / "reference.yml").read_bytes()
    reference = _validate(package, contract)
    original_layers = pyogrio.list_layers
    original_rglob = Path.rglob

    def reversed_layers(*args: Any, **kwargs: Any) -> Any:
        return original_layers(*args, **kwargs)[::-1]

    def reversed_paths(path: Path, *args: Any, **kwargs: Any) -> Iterator[Path]:
        return iter(reversed(list(original_rglob(path, *args, **kwargs))))

    monkeypatch.setattr(pyogrio, "list_layers", reversed_layers)
    monkeypatch.setattr(Path, "rglob", reversed_paths)
    for index, names in enumerate((("z", "é", "a"), ("a", "é", "z"))):
        root = tmp_path / f"temporary-{index}-é"
        root.mkdir()
        for name in names:
            (root / name).write_text(name)
        # tempfile caches the chosen root, so set it explicitly for same-process evidence.
        monkeypatch.setattr(tempfile, "tempdir", str(root))
        result = _validate(package, contract)
        assert result == reference
        assert serialize_validation_result_json(result) == serialize_validation_result_json(
            reference
        )
        assert sorted(p.name for p in root.iterdir()) == sorted(names)


@pytest.mark.skipif(sys.platform != "linux", reason="Required locale/hash-seed evidence is Linux")
@pytest.mark.parametrize("package_name", ["baseline.zip", "invalid_line.gpkg"])
def test_installed_cli_is_identical_across_hash_seeds_locales_and_filesystem_creation_order(
    tmp_path: Path, package_name: str
) -> None:
    package = (_CORPUS / "packages" / package_name).read_bytes()
    contract = (_CORPUS / "contracts" / "reference.yml").read_bytes()
    reference = _validate(package, contract)
    canonical = serialize_validation_result_json(reference)
    script = Path(sys.executable).parent / "geolint"
    reference_artifact = tmp_path / "reference.gpkg"
    write_findings_geopackage(reference, reference_artifact)
    logical = inspect_findings(reference_artifact)

    for locale_name in ("C", "en_US.UTF-8"):
        for seed in ("0", "1", "8675309"):
            root = tmp_path / f"{locale_name}-{seed}-é"
            root.mkdir()
            names = ["z", "é", "a"]
            if seed == "1":
                names.reverse()
            for name in names:
                (root / name).write_text(name)
            temporary = root / "temporary"
            temporary.mkdir()
            package_path, contract_path = root / "package.bin", root / "contract.yml"
            package_path.write_bytes(package)
            contract_path.write_bytes(contract)
            environment = {
                **os.environ,
                "PYTHONHASHSEED": seed,
                "LC_ALL": locale_name,
                "LANG": locale_name,
                "TMPDIR": str(temporary),
                "TEMP": str(temporary),
                "TMP": str(temporary),
            }
            locale_check = subprocess.run(
                [sys.executable, "-c", "import locale; locale.setlocale(locale.LC_ALL, '')"],
                env=environment,
                capture_output=True,
                timeout=30,
                check=False,
            )
            assert locale_check.returncode == 0, (
                f"Required Linux locale {locale_name} is unavailable; "
                "run sudo locale-gen en_US.UTF-8. " + locale_check.stderr.decode()
            )
            artifact = root / "findings.gpkg"
            process = subprocess.run(
                [
                    str(script),
                    "validate",
                    str(package_path),
                    "--contract",
                    str(contract_path),
                    "--findings",
                    str(artifact),
                    "--status",
                    "never",
                ],
                cwd=root,
                env=environment,
                capture_output=True,
                timeout=30,
                check=False,
            )
            assert process.returncode == (0 if reference.verdict == "pass" else 1), process.stderr
            assert process.stderr == b""
            assert (
                json.loads(process.stdout)["provenance"]["compatibility_manifest"]
                == (json.loads(canonical)["provenance"]["compatibility_manifest"])
            )
            assert process.stdout == canonical
            assert inspect_findings(artifact) == logical
            assert list(temporary.iterdir()) == []
