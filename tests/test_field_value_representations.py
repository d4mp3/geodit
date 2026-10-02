"""Field values in representations the native reader should never produce.

Each test replaces the field data the native read returns and asserts the public
outcome, so a value only fails the Rule that reads it and the variable-width budget
still runs value by value.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import numpy as np
import pyogrio.raw
import pytest
from numpy.typing import NDArray

from geolint_core import (
    ExecutionControl,
    ResourceBudget,
    TechnicalFailure,
    ValidationResult,
    Verdict,
    validate_delivery_package,
)


def _geopackage_bytes(path: Path, values: NDArray[np.generic]) -> bytes:
    pyogrio.raw.write(path, None, [values], ["value"], layer="records", driver="GPKG")
    return path.read_bytes()


def _binary_geopackage_bytes(path: Path) -> bytes:
    pyogrio.raw.write(
        path,
        None,
        [np.asarray([1, 2], dtype=np.int64)],
        ["sequence"],
        layer="records",
        driver="GPKG",
    )
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute('ALTER TABLE "records" ADD COLUMN "value" BLOB')
        connection.execute('UPDATE "records" SET "value" = ?', (b"\x00",))
    return path.read_bytes()


def _contract_bytes(*, unique_values: bool) -> bytes:
    unique_rule = """\
  - rule_id: values_unique
    type: unique_values
    severity: error
    suggested_action: Populate unique values.
    config: {layer: records, field: value, null_policy: reject}
"""
    return f"""\
schema_version: 1
contract_id: phase01-reference
contract_version: 1.0.0
expected_crs: EPSG:2180
rules:
{unique_rule if unique_values else ""}\
  - rule_id: value_required
    type: required_columns
    severity: error
    suggested_action: Add the value field.
    config: {{layer: records, columns: [value]}}
  - rule_id: records_required
    type: required_layers
    severity: error
    suggested_action: Add records.
    config: {{layers: [records]}}
""".encode()


def _read_field_values(monkeypatch: pytest.MonkeyPatch, values: NDArray[np.generic]) -> None:
    native_read = pyogrio.raw.read

    def read(*args: object, **kwargs: object) -> tuple[object, object, object, object]:
        metadata, fids, geometry, field_data = native_read(*args, **kwargs)
        replaced = list(field_data)
        # The native read returns fresh arrays, which the adapter may canonicalise in place.
        replaced[list(metadata["fields"]).index("value")] = values.copy()
        return metadata, fids, geometry, replaced

    monkeypatch.setattr(pyogrio.raw, "read", read)


def _validate(
    package_bytes: bytes,
    *,
    unique_values: bool,
    resource_budget: ResourceBudget | None = None,
) -> ValidationResult:
    return validate_delivery_package(
        package_bytes,
        _contract_bytes(unique_values=unique_values),
        resource_budget=resource_budget or ResourceBudget.phase01_local_v1(),
        execution_control=ExecutionControl(max_elapsed_seconds=5.0),
    )


@pytest.mark.parametrize(
    ("binary", "values"),
    [
        (False, np.asarray([b"a", b"b"], dtype=object)),
        (True, np.asarray(["a", "b"], dtype=object)),
    ],
    ids=["bytes_in_text", "text_in_binary"],
)
def test_a_mistyped_variable_width_value_fails_only_the_rule_that_reads_it(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    binary: bool,
    values: NDArray[np.generic],
) -> None:
    package_bytes = (
        _binary_geopackage_bytes(tmp_path / "source.gpkg")
        if binary
        else _geopackage_bytes(tmp_path / "source.gpkg", np.asarray(["a", "b"], dtype=object))
    )
    _read_field_values(monkeypatch, values)

    unread = _validate(package_bytes, unique_values=False)
    with pytest.raises(TechnicalFailure) as error:
        _validate(package_bytes, unique_values=True)

    assert unread.verdict is Verdict.PASS
    assert error.value.code == "delivery_package_unreadable"
    assert error.value.message == (
        "Delivery Package field value has an invalid source representation."
    )


@pytest.mark.parametrize("value", [np.float64("nan"), np.datetime64("NaT"), 1])
def test_a_variable_width_value_that_is_neither_text_nor_bytes_fails_the_read(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    value: object,
) -> None:
    package_bytes = _geopackage_bytes(
        tmp_path / "source.gpkg", np.asarray(["a", "b"], dtype=object)
    )
    _read_field_values(monkeypatch, np.asarray(["a", value], dtype=object))

    with pytest.raises(TechnicalFailure) as error:
        _validate(package_bytes, unique_values=False)

    assert error.value.code == "delivery_package_unreadable"
    assert error.value.message == "GeoPackage Delivery Package could not be read completely."


def test_an_oversized_value_fails_before_a_later_value_is_inspected(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    package_bytes = _geopackage_bytes(
        tmp_path / "source.gpkg", np.asarray(["a", "b"], dtype=object)
    )
    _read_field_values(monkeypatch, np.asarray(["abc", 1], dtype=object))
    budget = replace(ResourceBudget.phase01_local_v1(), max_variable_width_value_bytes=2)

    with pytest.raises(TechnicalFailure) as error:
        _validate(package_bytes, unique_values=False, resource_budget=budget)

    assert error.value.code == "validation_work_limit_exceeded"
    assert error.value.message == (
        "Delivery Package exceeds the configured bytes per variable-width value limit."
    )


def test_an_unconvertible_scalar_fails_only_the_rule_that_reads_it(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    package_bytes = _geopackage_bytes(tmp_path / "source.gpkg", np.asarray([1, 2], dtype=np.int64))
    _read_field_values(monkeypatch, np.asarray([1, "not an integer"], dtype=object))

    unread = _validate(package_bytes, unique_values=False)
    with pytest.raises(TechnicalFailure) as error:
        _validate(package_bytes, unique_values=True)

    assert unread.verdict is Verdict.PASS
    assert error.value.code == "engine_internal_error"
