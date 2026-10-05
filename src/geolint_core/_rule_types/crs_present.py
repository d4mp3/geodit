from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated

from geolint_core._facts import _Fact, _FactKind, _layer_fact
from geolint_core._findings import _LayerTarget
from geolint_core._rule_types._rule_type import _RuleFacts, _RuleType
from geolint_core._validation_contract._specification import _LayerName, _Rejection

if TYPE_CHECKING:
    from geolint_core._rule_types._run import _RuleRun


@dataclass(frozen=True)
class _CrsPresentConfiguration:
    layer: Annotated[
        str,
        _LayerName(
            missing=_Rejection("missing_required_field", "crs_present config is missing layer."),
            invalid=_Rejection("invalid_layer_name", "Rule layer must be non-empty text."),
        ),
    ]


def _facts(configuration: _CrsPresentConfiguration) -> _RuleFacts:
    layer = configuration.layer
    return _RuleFacts(
        requires=(_layer_fact(layer),),
        produces=(_Fact(_FactKind.CRS_PRESENT, (layer,)),),
    )


def _repeated_selector(configuration: _CrsPresentConfiguration) -> tuple[str, ...]:
    return (configuration.layer,)


def _evaluate(run: _RuleRun, configuration: _CrsPresentConfiguration) -> None:
    from pyproj import CRS
    from pyproj.exceptions import CRSError

    from geolint_core._dataset import _CrsStatus

    layer = configuration.layer
    geometry = run.layers[layer].geometry
    crs = None if geometry is None else geometry.crs
    if geometry is not None and geometry.crs_status is _CrsStatus.UNUSABLE:
        reason = "unusable"
    elif geometry is not None and geometry.crs_status is _CrsStatus.USABLE and crs is not None:
        try:
            CRS.from_user_input(crs)
        except CRSError:
            reason = "unusable"
        else:
            return
    else:
        reason = "missing"

    message = (
        f"Layer '{layer}' has no coordinate reference system."
        if reason == "missing"
        else f"Layer '{layer}' has an unusable coordinate reference system."
    )
    run.emit(_LayerTarget(layer), message, {"layer": layer, "reason": reason})


RULE_TYPE = _RuleType(
    name="crs_present",
    configuration=_CrsPresentConfiguration,
    unknown_field=_Rejection("unknown_field", "crs_present config contains an unknown field."),
    facts=_facts,
    evaluate=_evaluate,
    repeated_selector=_repeated_selector,
)
