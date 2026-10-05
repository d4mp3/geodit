from __future__ import annotations

from shapely import from_wkt
from shapely.geometry import LineString, Point, Polygon
from shapely.geometry.base import BaseGeometry

from geolint_core import FeatureTarget, LayerTarget, RuleOutcomeStatus, Verdict
from geolint_core._dataset import (
    _Dataset,
    _LogicalType,
    build_dataset,
    build_field,
    build_geometry_column,
    build_layer,
)
from support.contracts import contract, rule
from support.validation import evaluate

_BOW_TIE = Polygon([(0, 0), (2, 2), (2, 0), (0, 2), (0, 0)])
_VALID_Z_AND_M = (Point(1, 2, 3), from_wkt("POINT M (4 5 6)"), LineString([(0, 0), (1, 1)]))
_MIXED = (None, Point(), _BOW_TIE, *_VALID_Z_AND_M)


def _contract_bytes() -> bytes:
    return contract(
        rule(
            "geometry_valid",
            "geometry_valid",
            "{layer: features}",
            suggested_action="Repair invalid geometry.",
        ),
        rule(
            "geometry_not_empty",
            "geometry_not_empty",
            "{layer: features}",
            suggested_action="Add geometry.",
        ),
        rule(
            "features_required",
            "required_layers",
            "{layers: [features]}",
            suggested_action="Add features.",
        ),
    )


def _features(*geometries: BaseGeometry | None) -> _Dataset:
    return build_dataset(
        build_layer("features", geometry=build_geometry_column(geometries, crs="EPSG:2180"))
    )


def test_geometry_rules_report_null_empty_and_invalid_without_excluding_valid_peers() -> None:
    dataset = _features(*_MIXED)

    first = evaluate(dataset, _contract_bytes())
    second = evaluate(dataset, _contract_bytes())

    assert first == second
    assert first.verdict is Verdict.FAIL
    observed_findings = tuple((finding.rule_id, finding.target) for finding in first.findings)
    assert observed_findings == (
        ("geometry_valid", FeatureTarget("features", 2)),
        ("geometry_not_empty", FeatureTarget("features", 0)),
        ("geometry_not_empty", FeatureTarget("features", 1)),
    )
    assert tuple(finding.details["reason"] for finding in first.findings) == (
        "invalid",
        "null",
        "empty",
    )
    assert tuple(finding.finding_id for finding in first.findings) == (
        "F000001",
        "F000002",
        "F000003",
    )
    assert all(finding.diagnostic_geometry is None for finding in first.findings)
    assert tuple(outcome.status for outcome in first.rule_outcomes) == (
        RuleOutcomeStatus.COMPLETED,
        RuleOutcomeStatus.COMPLETED,
        RuleOutcomeStatus.COMPLETED,
    )
    assert tuple(outcome.finding_count for outcome in first.rule_outcomes) == (1, 2, 0)


def test_missing_geometry_column_reports_layer_finding_and_withholds_validity() -> None:
    dataset = build_dataset(
        build_layer("features", fields=[build_field("name", _LogicalType.STRING, ["a", "b"])])
    )

    result = evaluate(dataset, _contract_bytes())

    assert result.verdict is Verdict.FAIL
    assert len(result.findings) == 1
    assert result.findings[0].rule_id == "geometry_not_empty"
    assert result.findings[0].target == LayerTarget("features")
    assert result.findings[0].details == {"layer": "features", "reason": "missing_geometry_column"}
    assert result.findings[0].diagnostic_geometry is None
    assert result.rule_outcomes[0].status is RuleOutcomeStatus.NOT_EVALUATED
    assert result.rule_outcomes[0].root_blocking_finding_ids == ("F000001",)
    assert result.rule_outcomes[1].status is RuleOutcomeStatus.COMPLETED


def test_valid_z_and_m_geometries_pass_both_rules() -> None:
    result = evaluate(_features(*_VALID_Z_AND_M), _contract_bytes())

    assert result.verdict is Verdict.PASS
    assert result.findings == ()
    assert all(outcome.status is RuleOutcomeStatus.COMPLETED for outcome in result.rule_outcomes)


def test_validity_emits_one_finding_for_each_invalid_eligible_feature() -> None:
    invalid_polygon = Polygon([(3, 0), (5, 2), (5, 0), (3, 2), (3, 0)])
    point_z, point_m, _ = _VALID_Z_AND_M

    result = evaluate(
        _features(None, Point(), _BOW_TIE, point_z, point_m, invalid_polygon), _contract_bytes()
    )

    assert tuple(
        finding.target for finding in result.findings if finding.rule_id == "geometry_valid"
    ) == (FeatureTarget("features", 2), FeatureTarget("features", 5))
    assert result.rule_outcomes[0].finding_count == 2
