from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import pytest
from shapely.geometry import Point

from geolint_core import TechnicalFailure, ValidationContract, load_validation_contract
from geolint_core._dataset import build_dataset, build_geometry_column, build_layer
from geolint_core._rule_types._run import _RuleRun
from geolint_core._validation_contract._plan import _PlannedRule
from support.contracts import contract, rule
from support.validation import evaluate_contract


def _evaluating(
    loaded: ValidationContract, evaluate: Callable[[_RuleRun, object], None]
) -> ValidationContract:
    """The contract with every Rule evaluated by `evaluate` instead of its Rule Type."""

    def substituted(planned: _PlannedRule) -> _PlannedRule:
        declaration = planned.declaration
        rule_type = replace(declaration.rule_type, evaluate=evaluate)
        return replace(planned, declaration=replace(declaration, rule_type=rule_type))

    plan = loaded._plan
    return replace(
        loaded,
        _plan=replace(
            plan,
            declaration_order=tuple(map(substituted, plan.declaration_order)),
            execution_order=tuple(map(substituted, plan.execution_order)),
        ),
    )


@pytest.mark.parametrize(
    ("contract_value", "need"),
    [("boundary", "Boundary"), ("expected_crs", "expected CRS")],
)
def test_a_rule_cannot_read_a_contract_value_its_rule_type_does_not_declare(
    contract_value: str, need: str
) -> None:
    loaded = load_validation_contract(
        contract(
            rule("lines_required", "required_layers", "{layers: [lines]}"),
            boundary="{bbox: [0, 0, 10, 10]}",
        )
    )

    def read_undeclared(run: _RuleRun, _configuration: object) -> None:
        getattr(run, contract_value)

    with pytest.raises(TechnicalFailure) as failure:
        evaluate_contract(build_dataset(build_layer("lines")), _evaluating(loaded, read_undeclared))

    assert failure.value.code == "engine_internal_error"
    assert isinstance(failure.value.__cause__, AssertionError)
    assert str(failure.value.__cause__) == f"required_layers does not declare the {need} need"


@pytest.mark.parametrize(
    ("accessor", "fact"), [("geometry", "geometry_usable"), ("crs", "crs_present")]
)
def test_a_rule_cannot_read_data_whose_fact_it_does_not_require(accessor: str, fact: str) -> None:
    loaded = load_validation_contract(
        contract(rule("lines_required", "required_layers", "{layers: [lines]}"))
    )

    def read_unrequired(run: _RuleRun, _configuration: object) -> None:
        getattr(run, accessor)("lines")

    lines = build_layer("lines", geometry=build_geometry_column([Point(1, 2)], crs="EPSG:2180"))
    with pytest.raises(TechnicalFailure) as failure:
        evaluate_contract(build_dataset(lines), _evaluating(loaded, read_unrequired))

    assert failure.value.code == "engine_internal_error"
    assert isinstance(failure.value.__cause__, AssertionError)
    assert str(failure.value.__cause__) == f"required_layers does not require the {fact} fact"
