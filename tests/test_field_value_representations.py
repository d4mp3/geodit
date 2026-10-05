"""Field values in representations the native reader should never produce.

Each test replaces the field data the native read returns and asserts the public
outcome, so a value only fails the Rule that reads it, through the core and the CLI
alike, and the variable-width budget still runs value by value.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from numpy.typing import NDArray

from geolint_core import ResourceBudget, TechnicalFailure, Verdict
from support.contracts import contract, rule
from support.dataset_artifacts import Layer, geopackage, misread_field
from support.validation import validate, validate_through_core_and_cli


def _records(values: NDArray[np.generic]) -> Layer:
    return Layer("records", {"value": values})


def _binary_records(path: Path) -> bytes:
    geopackage(path, Layer("records", {"sequence": np.asarray([1, 2], dtype=np.int64)}))
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute('ALTER TABLE "records" ADD COLUMN "value" BLOB')
        connection.execute('UPDATE "records" SET "value" = ?', (b"\x00",))
    return path.read_bytes()


def _contract_bytes(*, unique_values: bool) -> bytes:
    unique_rule = rule(
        "values_unique",
        "unique_values",
        "{layer: records, field: value, null_policy: reject}",
        suggested_action="Populate unique values.",
    )
    return contract(
        *([unique_rule] if unique_values else []),
        rule(
            "value_required",
            "required_columns",
            "{layer: records, columns: [value]}",
            suggested_action="Add the value field.",
        ),
        rule(
            "records_required",
            "required_layers",
            "{layers: [records]}",
            suggested_action="Add records.",
        ),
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
        _binary_records(tmp_path / "source.gpkg")
        if binary
        else geopackage(tmp_path / "source.gpkg", _records(np.asarray(["a", "b"], dtype=object)))
    )
    misread_field(monkeypatch, "value", values)

    _assert_only_the_reading_rule_fails(package_bytes)


def _assert_only_the_reading_rule_fails(package_bytes: bytes) -> None:
    unread = validate_through_core_and_cli(package_bytes, _contract_bytes(unique_values=False))
    with pytest.raises(TechnicalFailure) as error:
        validate_through_core_and_cli(package_bytes, _contract_bytes(unique_values=True))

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
    package_bytes = geopackage(
        tmp_path / "source.gpkg", _records(np.asarray(["a", "b"], dtype=object))
    )
    misread_field(monkeypatch, "value", np.asarray(["a", value], dtype=object))

    with pytest.raises(TechnicalFailure) as error:
        validate(package_bytes, _contract_bytes(unique_values=False))

    assert error.value.code == "delivery_package_unreadable"
    assert error.value.message == "GeoPackage Delivery Package could not be read completely."


def test_an_oversized_value_fails_before_a_later_value_is_inspected(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    package_bytes = geopackage(
        tmp_path / "source.gpkg", _records(np.asarray(["a", "b"], dtype=object))
    )
    misread_field(monkeypatch, "value", np.asarray(["abc", 1], dtype=object))
    budget = replace(ResourceBudget.phase01_local_v1(), max_variable_width_value_bytes=2)

    with pytest.raises(TechnicalFailure) as error:
        validate(package_bytes, _contract_bytes(unique_values=False), resource_budget=budget)

    assert error.value.code == "validation_work_limit_exceeded"
    assert error.value.message == (
        "Delivery Package exceeds the configured bytes per variable-width value limit."
    )


@pytest.mark.parametrize(
    "stored",
    [np.asarray([1, 2], dtype=np.int64), np.asarray([0.5, 1.5], dtype=np.float64)],
    ids=["integer", "real"],
)
def test_an_unconvertible_scalar_fails_only_the_rule_that_reads_it(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    stored: NDArray[np.generic],
) -> None:
    package_bytes = geopackage(tmp_path / "source.gpkg", _records(stored))
    misread_field(monkeypatch, "value", np.asarray([stored[0], "not a number"], dtype=object))

    _assert_only_the_reading_rule_fails(package_bytes)
