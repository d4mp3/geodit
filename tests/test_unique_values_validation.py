from __future__ import annotations

import json
import warnings
from collections.abc import Mapping, Sequence
from hashlib import sha256
from pathlib import Path

import numpy as np
import pyogrio.raw
import pytest
from click.testing import CliRunner
from numpy.typing import NDArray
from shapely import to_wkb
from shapely.geometry import Point, Polygon

from geolint_cli.main import click_cli as cli
from geolint_core import (
    ExecutionControl,
    ResourceBudget,
    RuleOutcomeStatus,
    Severity,
    ValidationResult,
    Verdict,
    validate_delivery_package,
)


def _geopackage_bytes(path: Path, values: Sequence[str | None]) -> bytes:
    value_array = np.asarray([value or "" for value in values], dtype=object)
    null_mask = np.asarray([value is None for value in values])
    pyogrio.raw.write(
        path,
        None,
        [value_array],
        ["record_id"],
        field_mask=[null_mask],
        layer="records",
        driver="GPKG",
    )
    return path.read_bytes()


def _contract_bytes(*, null_policy: str = "reject", field: str = "record_id") -> bytes:
    return f"""\
schema_version: 1
contract_id: phase01-reference
contract_version: 1.0.0
expected_crs: EPSG:2180
rules:
  - rule_id: selected_values_unique
    type: unique_values
    severity: error
    suggested_action: Populate every selected field with a unique value.
    config: {{layer: records, field: {field}, null_policy: {null_policy}}}
  - rule_id: selected_field_required
    type: required_columns
    severity: error
    suggested_action: Add the selected field.
    config: {{layer: records, columns: [{field}]}}
  - rule_id: records_required
    type: required_layers
    severity: error
    suggested_action: Add records.
    config: {{layers: [records]}}
""".encode()


def _validate(package_bytes: bytes, contract_bytes: bytes) -> ValidationResult:
    return validate_delivery_package(
        package_bytes,
        contract_bytes,
        resource_budget=ResourceBudget.phase01_local_v1(),
        execution_control=ExecutionControl(max_elapsed_seconds=1.0),
    )


def _observed_string(value: str) -> dict[str, object]:
    canonical = b"string:" + value.encode()
    return {
        "type": "string",
        "display": value,
        "truncated": False,
        "byte_length": len(canonical),
        "sha256": f"sha256:{sha256(canonical).hexdigest()}",
    }


def test_duplicate_group_reports_every_member_in_source_feature_order(
    tmp_path: Path,
) -> None:
    package_bytes = _geopackage_bytes(
        tmp_path / "source.gpkg",
        ["same", "unique", "same", "same"],
    )

    first = _validate(package_bytes, _contract_bytes())
    second = _validate(package_bytes, _contract_bytes())

    assert first == second
    assert first.verdict is Verdict.FAIL
    assert tuple(finding.finding_id for finding in first.findings) == (
        "F000001",
        "F000002",
        "F000003",
    )
    assert tuple(finding.target for finding in first.findings) == (
        {"kind": "feature", "layer": "records", "feature_ref": {"index": 0}},
        {"kind": "feature", "layer": "records", "feature_ref": {"index": 2}},
        {"kind": "feature", "layer": "records", "feature_ref": {"index": 3}},
    )
    assert all(finding.severity is Severity.ERROR for finding in first.findings)
    assert all(
        finding.message == "Field 'record_id' in layer 'records' contains a duplicate value."
        for finding in first.findings
    )
    assert all(
        finding.details
        == {
            "layer": "records",
            "field": "record_id",
            "observed_value": _observed_string("same"),
        }
        for finding in first.findings
    )
    assert first.rule_outcomes[0].status is RuleOutcomeStatus.COMPLETED
    assert first.rule_outcomes[0].finding_count == 3


def test_exact_text_values_are_not_normalized_or_coerced(tmp_path: Path) -> None:
    values = [
        "1",
        "01",
        " Same",
        "same",
        "\N{LATIN SMALL LETTER E WITH ACUTE}",
        "e\N{COMBINING ACUTE ACCENT}",
    ]

    result = _validate(
        _geopackage_bytes(tmp_path / "source.gpkg", values),
        _contract_bytes(),
    )

    assert result.verdict is Verdict.PASS
    assert result.findings == ()


@pytest.mark.parametrize(
    ("values", "value_type", "display"),
    [
        (np.asarray([True, True], dtype=np.bool_), "boolean", "true"),
        (np.asarray([7, 7], dtype=np.int64), "integer", "7"),
        (np.asarray([1.25, 1.25], dtype=np.float64), "real", "1.25"),
        (
            np.asarray(["2026-01-02", "2026-01-02"], dtype="datetime64[D]"),
            "date",
            "2026-01-02",
        ),
        (
            np.asarray(
                ["2026-01-02T03:04:05", "2026-01-02T03:04:05"],
                dtype="datetime64[s]",
            ),
            "datetime",
            "2026-01-02T03:04:05.000",
        ),
    ],
)
def test_duplicate_diagnostics_preserve_source_scalar_type(
    tmp_path: Path,
    values: NDArray[np.generic],
    value_type: str,
    display: str,
) -> None:
    delivery_path = tmp_path / f"{value_type}.gpkg"
    pyogrio.raw.write(
        delivery_path,
        None,
        [values],
        ["typed_value"],
        layer="records",
        driver="GPKG",
    )

    result = _validate(
        delivery_path.read_bytes(),
        _contract_bytes(field="typed_value"),
    )

    observed = result.findings[0].details["observed_value"]
    assert isinstance(observed, Mapping)
    assert observed["type"] == value_type
    assert observed["display"] == display


def test_reject_reports_each_null_while_ignore_excludes_nulls(tmp_path: Path) -> None:
    package_bytes = _geopackage_bytes(
        tmp_path / "source.gpkg",
        [None, "present", None],
    )

    rejected = _validate(package_bytes, _contract_bytes(null_policy="reject"))
    ignored = _validate(package_bytes, _contract_bytes(null_policy="ignore"))

    assert tuple(finding.target["feature_ref"] for finding in rejected.findings) == (
        {"index": 0},
        {"index": 2},
    )
    assert all(
        finding.message == "Field 'record_id' in layer 'records' contains a rejected null value."
        for finding in rejected.findings
    )
    assert all(
        finding.details
        == {
            "layer": "records",
            "field": "record_id",
            "observed_value": {
                "type": "null",
                "display": "null",
                "truncated": False,
                "byte_length": 4,
                "sha256": f"sha256:{sha256(b'null').hexdigest()}",
            },
        }
        for finding in rejected.findings
    )
    assert ignored.verdict is Verdict.PASS
    assert ignored.findings == ()


def test_observed_value_display_is_utf8_bounded_and_retains_complete_identity(
    tmp_path: Path,
) -> None:
    value = "\N{EURO SIGN}" * 300
    canonical = b"string:" + value.encode()

    result = _validate(
        _geopackage_bytes(tmp_path / "source.gpkg", [value, value]),
        _contract_bytes(),
    )

    observed = result.findings[0].details["observed_value"]
    assert isinstance(observed, Mapping)
    assert observed == {
        "type": "string",
        "display": "\N{EURO SIGN}" * 170,
        "truncated": True,
        "byte_length": len(canonical),
        "sha256": f"sha256:{sha256(canonical).hexdigest()}",
    }
    assert len(observed["display"].encode()) <= 512


def test_duplicate_feature_finding_uses_a_safe_representative_point(
    tmp_path: Path,
) -> None:
    delivery_path = tmp_path / "spatial.gpkg"
    pyogrio.raw.write(
        delivery_path,
        np.asarray([to_wkb(Point(500_001, 300_002)), to_wkb(Point(500_003, 300_004))]),
        [np.asarray(["same", "same"], dtype=object)],
        ["record_id"],
        layer="records",
        driver="GPKG",
        geometry_type="Point",
        crs="EPSG:2180",
    )

    result = _validate(delivery_path.read_bytes(), _contract_bytes())

    assert tuple(finding.diagnostic_geometry for finding in result.findings) == (
        {"type": "Point", "coordinates": (500_001.0, 300_002.0)},
        {"type": "Point", "coordinates": (500_003.0, 300_004.0)},
    )


@pytest.mark.parametrize(
    "geometries",
    [
        np.asarray([None, None], dtype=object),
        np.asarray([to_wkb(Point()), to_wkb(Point())], dtype=object),
        np.asarray(
            [
                to_wkb(Polygon([(0, 0), (1, 1), (1, 0), (0, 1), (0, 0)])),
                to_wkb(Polygon([(2, 0), (3, 1), (3, 0), (2, 1), (2, 0)])),
            ],
            dtype=object,
        ),
    ],
    ids=["null", "empty", "invalid"],
)
def test_duplicate_feature_finding_omits_unsafe_geometry(
    tmp_path: Path,
    geometries: NDArray[np.object_],
) -> None:
    delivery_path = tmp_path / "unsafe-geometry.gpkg"
    pyogrio.raw.write(
        delivery_path,
        geometries,
        [np.asarray(["same", "same"], dtype=object)],
        ["record_id"],
        layer="records",
        driver="GPKG",
        geometry_type="Unknown",
        crs="EPSG:2180",
    )

    result = _validate(delivery_path.read_bytes(), _contract_bytes())

    assert all(finding.diagnostic_geometry is None for finding in result.findings)


@pytest.mark.parametrize(
    ("crs", "point"),
    [
        (None, Point(500_001, 300_002)),
        ("EPSG:4326", Point(0, 100)),
    ],
    ids=["absent-crs", "non-finite-transformation"],
)
def test_duplicate_feature_finding_omits_an_unlocatable_point(
    tmp_path: Path,
    crs: str | None,
    point: Point,
) -> None:
    delivery_path = tmp_path / "unlocatable.gpkg"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        pyogrio.raw.write(
            delivery_path,
            np.asarray([to_wkb(point), to_wkb(point)]),
            [np.asarray(["same", "same"], dtype=object)],
            ["record_id"],
            layer="records",
            driver="GPKG",
            geometry_type="Point",
            crs=crs,
        )

    result = _validate(delivery_path.read_bytes(), _contract_bytes())

    assert all(finding.diagnostic_geometry is None for finding in result.findings)


def test_unique_values_is_not_evaluated_when_its_field_is_unavailable(
    tmp_path: Path,
) -> None:
    delivery_path = tmp_path / "source.gpkg"
    pyogrio.raw.write(
        delivery_path,
        None,
        [np.asarray(["same", "same"], dtype=object)],
        ["other_id"],
        layer="records",
        driver="GPKG",
    )

    result = _validate(delivery_path.read_bytes(), _contract_bytes())

    assert len(result.findings) == 1
    assert result.findings[0].rule_id == "selected_field_required"
    assert result.rule_outcomes[0].status is RuleOutcomeStatus.NOT_EVALUATED
    assert result.rule_outcomes[0].root_blocking_finding_ids == ("F000001",)


def test_cli_reports_duplicate_members_with_typed_observed_values(tmp_path: Path) -> None:
    delivery_path = tmp_path / "source.gpkg"
    contract_path = tmp_path / "contract.yml"
    _geopackage_bytes(delivery_path, ["duplicate", "duplicate"])
    contract_path.write_bytes(_contract_bytes())

    cli_result = CliRunner().invoke(
        cli,
        ["validate", str(delivery_path), "--contract", str(contract_path)],
    )

    document = json.loads(cli_result.stdout_bytes)
    assert cli_result.exit_code == 1
    assert document["verdict"] == "fail"
    assert [finding["target"]["feature_ref"]["index"] for finding in document["findings"]] == [
        0,
        1,
    ]
    assert document["findings"][0]["details"]["observed_value"] == _observed_string("duplicate")
