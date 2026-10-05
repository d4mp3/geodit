from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from typing import TYPE_CHECKING, Annotated

from geolint_core._facts import _Fact, _FactKind, _layer_fact
from geolint_core._findings import _LayerTarget
from geolint_core._rule_types._rule_type import _RuleFacts, _RuleType
from geolint_core._technical_failure import TechnicalFailure
from geolint_core._validation_contract._specification import _LayerName, _Rejection

if TYPE_CHECKING:
    from pyproj import CRS

    from geolint_core._rule_types._run import _RuleRun


@dataclass(frozen=True)
class _CrsMatchesConfiguration:
    layer: Annotated[
        str,
        _LayerName(
            missing=_Rejection("missing_required_field", "crs_matches config is missing layer."),
            invalid=_Rejection("invalid_layer_name", "Rule layer must be non-empty text."),
        ),
    ]


def _facts(configuration: _CrsMatchesConfiguration) -> _RuleFacts:
    layer = configuration.layer
    return _RuleFacts(
        requires=(_layer_fact(layer), _Fact(_FactKind.CRS_PRESENT, (layer,))),
        produces=(_Fact(_FactKind.CRS_MATCHES, (layer,)),),
    )


def _repeated_selector(configuration: _CrsMatchesConfiguration) -> tuple[str, ...]:
    return (configuration.layer,)


def _evaluate(run: _RuleRun, configuration: _CrsMatchesConfiguration) -> None:
    from pyproj import CRS
    from pyproj.exceptions import CRSError

    layer = configuration.layer
    expected_crs = run.expected_crs
    geometry = run.layers[layer].geometry
    if geometry is None or geometry.crs is None:
        raise AssertionError("crs_matches requires the usable-CRS fact")
    try:
        actual = CRS.from_user_input(geometry.crs)
        expected = CRS.from_user_input(expected_crs)
    except CRSError as error:
        raise TechnicalFailure(
            "validation_engine_failed",
            "The validation engine could not evaluate a usable CRS.",
        ) from error

    if actual.equals(expected, ignore_axis_order=True):
        return

    actual_identifier = _crs_identifier(actual)
    run.emit(
        _LayerTarget(layer),
        (
            f"Layer '{layer}' uses coordinate reference system "
            f"'{actual_identifier}', not expected '{expected_crs}'."
        ),
        {
            "layer": layer,
            "actual_crs": actual_identifier,
            "expected_crs": expected_crs,
        },
    )


def _crs_identifier(crs: CRS) -> str:
    authority = crs.to_authority()
    if authority is not None:
        return f"{authority[0]}:{authority[1]}"
    fingerprint = sha256(crs.to_wkt().encode("utf-8")).hexdigest()
    return f"custom:sha256:{fingerprint}"


RULE_TYPE = _RuleType(
    name="crs_matches",
    configuration=_CrsMatchesConfiguration,
    unknown_field=_Rejection("unknown_field", "crs_matches config contains an unknown field."),
    facts=_facts,
    evaluate=_evaluate,
    repeated_selector=_repeated_selector,
)
