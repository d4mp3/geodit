from __future__ import annotations

import re

from shapely.geometry import Point

from geolint_core import (
    LayerTarget,
    RuleOutcomeStatus,
    Severity,
    Verdict,
    serialize_validation_result_json,
)
from geolint_core._dataset import (
    _CrsStatus,
    _Dataset,
    build_dataset,
    build_geometry_column,
    build_layer,
)
from support.contracts import contract, rule
from support.validation import evaluate


def _roads(*, crs: str | None = "EPSG:2180", crs_status: _CrsStatus | None = None) -> _Dataset:
    return build_dataset(
        build_layer(
            "roads", geometry=build_geometry_column([Point(1, 2)], crs=crs, crs_status=crs_status)
        )
    )


def _contract_bytes(*, expected_crs: str = "EPSG:2180") -> bytes:
    return contract(
        rule(
            "roads_crs_matches",
            "crs_matches",
            "{layer: roads}",
            suggested_action="Reproject roads to the expected CRS.",
        ),
        rule(
            "roads_crs_present",
            "crs_present",
            "{layer: roads}",
            suggested_action="Assign a usable CRS to roads.",
        ),
        rule(
            "roads_required", "required_layers", "{layers: [roads]}", suggested_action="Add roads."
        ),
        expected_crs=expected_crs,
    )


def test_missing_crs_produces_one_root_finding_and_withholds_the_usable_crs_fact() -> None:
    result = evaluate(_roads(crs=None), _contract_bytes())

    assert result.verdict is Verdict.FAIL
    assert tuple(outcome.status for outcome in result.rule_outcomes) == (
        RuleOutcomeStatus.NOT_EVALUATED,
        RuleOutcomeStatus.COMPLETED,
        RuleOutcomeStatus.COMPLETED,
    )
    assert result.rule_outcomes[0].root_blocking_finding_ids == ("F000001",)
    assert result.findings[0].rule_id == "roads_crs_present"
    assert result.findings[0].message == "Layer 'roads' has no coordinate reference system."
    assert result.findings[0].target == LayerTarget("roads")
    assert result.findings[0].details == {"layer": "roads", "reason": "missing"}


def test_unusable_crs_is_a_rule_finding_instead_of_a_technical_failure() -> None:
    result = evaluate(_roads(crs=None, crs_status=_CrsStatus.UNUSABLE), _contract_bytes())

    assert result.verdict is Verdict.FAIL
    assert result.rule_outcomes[0].status is RuleOutcomeStatus.NOT_EVALUATED
    assert result.rule_outcomes[0].root_blocking_finding_ids == ("F000001",)
    assert result.findings[0].rule_id == "roads_crs_present"
    assert result.findings[0].message == (
        "Layer 'roads' has an unusable coordinate reference system."
    )
    assert result.findings[0].details == {"layer": "roads", "reason": "unusable"}


def test_genuine_crs_mismatch_produces_the_configured_finding_without_reprojection() -> None:
    result = evaluate(_roads(crs="EPSG:4326"), _contract_bytes())

    assert result.verdict is Verdict.FAIL
    assert tuple(outcome.status for outcome in result.rule_outcomes) == (
        RuleOutcomeStatus.COMPLETED,
        RuleOutcomeStatus.COMPLETED,
        RuleOutcomeStatus.COMPLETED,
    )
    assert result.findings[0].rule_id == "roads_crs_matches"
    assert result.findings[0].severity is Severity.ERROR
    assert result.findings[0].suggested_action == ("Reproject roads to the expected CRS.")
    assert result.findings[0].message == (
        "Layer 'roads' uses coordinate reference system 'EPSG:4326', not expected 'EPSG:2180'."
    )
    assert result.findings[0].target == LayerTarget("roads")
    assert result.findings[0].details == {
        "layer": "roads",
        "actual_crs": "EPSG:4326",
        "expected_crs": "EPSG:2180",
    }
    assert result.findings[0].diagnostic_geometry is None


def test_axis_order_only_difference_is_semantically_equivalent_under_xy_policy() -> None:
    result = evaluate(_roads(crs="OGC:CRS84"), _contract_bytes(expected_crs="EPSG:4326"))

    assert result.verdict is Verdict.PASS
    assert result.findings == ()
    assert all(outcome.status is RuleOutcomeStatus.COMPLETED for outcome in result.rule_outcomes)


def test_authorityless_mismatch_uses_a_bounded_deterministic_crs_identifier() -> None:
    custom_crs = "+proj=aeqd +lat_0=10.123 +lon_0=20.456 +datum=WGS84 +units=m +no_defs +type=crs"
    dataset = _roads(crs=custom_crs)

    first = evaluate(dataset, _contract_bytes())
    second = evaluate(dataset, _contract_bytes())

    assert first == second
    actual_crs = first.findings[0].details["actual_crs"]
    assert isinstance(actual_crs, str)
    assert re.fullmatch(r"custom:sha256:[0-9a-f]{64}", actual_crs)
    assert custom_crs.encode() not in serialize_validation_result_json(first)
