from __future__ import annotations

from collections.abc import Mapping, Sequence
from hashlib import sha256

import numpy as np
import pytest
from shapely.geometry import Point, Polygon
from shapely.geometry.base import BaseGeometry

from geolint_core import (
    FeatureTarget,
    RuleOutcomeStatus,
    Severity,
    TechnicalFailure,
    ValidationResult,
    Verdict,
)
from geolint_core import Point as DiagnosticPoint
from geolint_core._dataset import (
    _Dataset,
    _FieldValue,
    _GeometryColumn,
    _LogicalType,
    build_dataset,
    build_field,
    build_geometry_column,
    build_layer,
)
from support.contracts import contract, rule
from support.validation import evaluate


def _records(
    values: Sequence[_FieldValue | None],
    logical_type: _LogicalType = _LogicalType.STRING,
    *,
    field: str = "record_id",
    geometry: _GeometryColumn | None = None,
) -> _Dataset:
    return build_dataset(
        build_layer("records", fields=[build_field(field, logical_type, values)], geometry=geometry)
    )


def _contract_bytes(*, null_policy: str = "reject", field: str = "record_id") -> bytes:
    return contract(
        rule(
            "selected_values_unique",
            "unique_values",
            f"{{layer: records, field: {field}, null_policy: {null_policy}}}",
            suggested_action="Populate every selected field with a unique value.",
        ),
        rule(
            "selected_field_required",
            "required_columns",
            f"{{layer: records, columns: [{field}]}}",
            suggested_action="Add the selected field.",
        ),
        rule(
            "records_required",
            "required_layers",
            "{layers: [records]}",
            suggested_action="Add records.",
        ),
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


def _observed_summaries(result: ValidationResult) -> list[tuple[object, object, object]]:
    summaries: list[tuple[object, object, object]] = []
    for finding in result.findings:
        observed = finding.details["observed_value"]
        assert isinstance(observed, Mapping)
        summaries.append((finding.target, observed["type"], observed["display"]))
    return summaries


def test_duplicate_group_reports_every_member_in_source_feature_order() -> None:
    dataset = _records(["same", "unique", "same", "same"])

    first = evaluate(dataset, _contract_bytes())
    second = evaluate(dataset, _contract_bytes())

    assert first == second
    assert first.verdict is Verdict.FAIL
    assert tuple(finding.finding_id for finding in first.findings) == (
        "F000001",
        "F000002",
        "F000003",
    )
    assert tuple(finding.target for finding in first.findings) == (
        FeatureTarget("records", 0),
        FeatureTarget("records", 2),
        FeatureTarget("records", 3),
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


def test_exact_text_values_are_not_normalized_or_coerced() -> None:
    values = [
        "1",
        "01",
        " Same",
        "same",
        "\N{LATIN SMALL LETTER E WITH ACUTE}",
        "e\N{COMBINING ACUTE ACCENT}",
    ]

    result = evaluate(_records(values), _contract_bytes())

    assert result.verdict is Verdict.PASS
    assert result.findings == ()


@pytest.mark.parametrize(
    ("logical_type", "value", "value_type", "display"),
    [
        (_LogicalType.BOOLEAN, True, "boolean", "true"),
        (_LogicalType.INTEGER, 7, "integer", "7"),
        (_LogicalType.REAL, 1.25, "real", "1.25"),
        (_LogicalType.DATE, "2026-01-02", "date", "2026-01-02"),
        (_LogicalType.TIME, "03:04:05.000", "time", "03:04:05.000"),
        (
            _LogicalType.DATETIME,
            "2026-01-02T03:04:05.000",
            "datetime",
            "2026-01-02T03:04:05.000",
        ),
    ],
)
def test_duplicate_diagnostics_preserve_source_scalar_type(
    logical_type: _LogicalType,
    value: _FieldValue,
    value_type: str,
    display: str,
) -> None:
    result = evaluate(
        _records([value, value], logical_type, field="typed_value"),
        _contract_bytes(field="typed_value"),
    )

    observed = result.findings[0].details["observed_value"]
    assert isinstance(observed, Mapping)
    assert observed["type"] == value_type
    assert observed["display"] == display


def test_reject_reports_each_null_while_ignore_excludes_nulls() -> None:
    dataset = _records([None, "present", None])

    rejected = evaluate(dataset, _contract_bytes(null_policy="reject"))
    ignored = evaluate(dataset, _contract_bytes(null_policy="ignore"))

    assert tuple(finding.target for finding in rejected.findings) == (
        FeatureTarget("records", 0),
        FeatureTarget("records", 2),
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


@pytest.mark.parametrize(
    ("logical_type", "value", "value_type", "display"),
    [
        (_LogicalType.INTEGER, 7, "integer", "7"),
        (_LogicalType.BOOLEAN, True, "boolean", "true"),
        (_LogicalType.DATE, "2026-01-02", "date", "2026-01-02"),
    ],
)
def test_nulls_beside_typed_duplicates_are_rejected_as_nulls(
    logical_type: _LogicalType,
    value: _FieldValue,
    value_type: str,
    display: str,
) -> None:
    result = evaluate(
        _records([value, None, value], logical_type, field="typed_value"),
        _contract_bytes(field="typed_value"),
    )

    assert _observed_summaries(result) == [
        (FeatureTarget("records", 0), value_type, display),
        (FeatureTarget("records", 1), "null", "null"),
        (FeatureTarget("records", 2), value_type, display),
    ]


def test_integers_beyond_the_int64_range_are_compared_and_displayed_exactly() -> None:
    # The GeoPackage adapter yields 2**63 for a nullable column holding the int64 maximum.
    result = evaluate(
        _records([2**63, None, 2**63, -(2**63), -(2**63)], _LogicalType.INTEGER),
        _contract_bytes(),
    )

    assert _observed_summaries(result) == [
        (FeatureTarget("records", 0), "integer", "9223372036854775808"),
        (FeatureTarget("records", 1), "null", "null"),
        (FeatureTarget("records", 2), "integer", "9223372036854775808"),
        (FeatureTarget("records", 3), "integer", "-9223372036854775808"),
        (FeatureTarget("records", 4), "integer", "-9223372036854775808"),
    ]


def test_real_values_name_infinities_and_zero() -> None:
    result = evaluate(
        _records(
            [None, float("inf"), float("inf"), -0.0, 0.0, float("-inf"), float("-inf")],
            _LogicalType.REAL,
        ),
        _contract_bytes(),
    )

    assert _observed_summaries(result) == [
        (FeatureTarget("records", 0), "null", "null"),
        (FeatureTarget("records", 1), "real", "Infinity"),
        (FeatureTarget("records", 2), "real", "Infinity"),
        (FeatureTarget("records", 3), "real", "0.0"),
        (FeatureTarget("records", 4), "real", "0.0"),
        (FeatureTarget("records", 5), "real", "-Infinity"),
        (FeatureTarget("records", 6), "real", "-Infinity"),
    ]


def test_reals_are_compared_and_displayed_at_their_binary64_value() -> None:
    # Adapters widen single-precision storage, so 0.1 arrives as its nearest float32.
    stored = float(np.float32(0.1))

    result = evaluate(_records([stored, stored, 0.1], _LogicalType.REAL), _contract_bytes())

    assert _observed_summaries(result) == [
        (FeatureTarget("records", 0), "real", "0.10000000149011612"),
        (FeatureTarget("records", 1), "real", "0.10000000149011612"),
    ]


def test_binary_duplicates_are_displayed_as_hex() -> None:
    result = evaluate(
        _records([b"\x00\xff", b"\x01", b"\x00\xff"], _LogicalType.BINARY), _contract_bytes()
    )

    canonical = b"binary:\x00\xff"
    assert [finding.target for finding in result.findings] == [
        FeatureTarget("records", 0),
        FeatureTarget("records", 2),
    ]
    assert result.findings[0].details["observed_value"] == {
        "type": "binary",
        "display": "00ff",
        "truncated": False,
        "byte_length": len(canonical),
        "sha256": f"sha256:{sha256(canonical).hexdigest()}",
    }


def test_json_text_duplicates_are_compared_as_exact_strings() -> None:
    result = evaluate(
        _records(['{"a": 1}', '{"a":1}', '{"a": 1}'], _LogicalType.JSON), _contract_bytes()
    )

    assert [finding.target for finding in result.findings] == [
        FeatureTarget("records", 0),
        FeatureTarget("records", 2),
    ]
    assert result.findings[0].details["observed_value"] == _observed_string('{"a": 1}')


def test_observed_value_display_is_utf8_bounded_and_retains_complete_identity() -> None:
    value = "\N{EURO SIGN}" * 300
    canonical = b"string:" + value.encode()

    result = evaluate(_records([value, value]), _contract_bytes())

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


def test_duplicate_feature_finding_uses_a_safe_representative_point() -> None:
    result = evaluate(
        _records(
            ["same", "same"],
            geometry=build_geometry_column(
                [Point(500_001, 300_002), Point(500_003, 300_004)], crs="EPSG:2180"
            ),
        ),
        _contract_bytes(),
    )

    assert tuple(finding.diagnostic_geometry for finding in result.findings) == (
        DiagnosticPoint(500_001.0, 300_002.0),
        DiagnosticPoint(500_003.0, 300_004.0),
    )


@pytest.mark.parametrize(
    "geometries",
    [
        [None, None],
        [Point(), Point()],
        [
            Polygon([(0, 0), (1, 1), (1, 0), (0, 1), (0, 0)]),
            Polygon([(2, 0), (3, 1), (3, 0), (2, 1), (2, 0)]),
        ],
    ],
    ids=["null", "empty", "invalid"],
)
def test_duplicate_feature_finding_omits_unsafe_geometry(
    geometries: Sequence[BaseGeometry | None],
) -> None:
    result = evaluate(
        _records(["same", "same"], geometry=build_geometry_column(geometries, crs="EPSG:2180")),
        _contract_bytes(),
    )

    assert len(result.findings) == 2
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
    crs: str | None,
    point: Point,
) -> None:
    result = evaluate(
        _records(["same", "same"], geometry=build_geometry_column([point, point], crs=crs)),
        _contract_bytes(),
    )

    assert len(result.findings) == 2
    assert all(finding.diagnostic_geometry is None for finding in result.findings)


def test_unique_values_is_not_evaluated_when_its_field_is_unavailable() -> None:
    result = evaluate(_records(["same", "same"], field="other_id"), _contract_bytes())

    assert len(result.findings) == 1
    assert result.findings[0].rule_id == "selected_field_required"
    assert result.rule_outcomes[0].status is RuleOutcomeStatus.NOT_EVALUATED
    assert result.rule_outcomes[0].root_blocking_finding_ids == ("F000001",)


def test_a_field_without_a_logical_type_cannot_be_compared_for_unique_values() -> None:
    dataset = build_dataset(
        build_layer("records", fields=[build_field("record_id", None, ["a", "b"])])
    )

    with pytest.raises(TechnicalFailure) as failure:
        evaluate(dataset, _contract_bytes())

    assert (failure.value.code, failure.value.details) == (
        "dataset_artifact_unreadable",
        {"format": "in_memory", "reason": "field_type_not_comparable"},
    )
