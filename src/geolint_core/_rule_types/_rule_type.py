from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

from geolint_core._facts import _Fact
from geolint_core._rule_types._configuration import (
    _Rejection,
    _Specification,
    configuration_specifications,
)
from geolint_core._severity import Severity

if TYPE_CHECKING:
    from _typeshed import DataclassInstance

    from geolint_core._rule_types._run import _RuleRun


class _ContractNeed(StrEnum):
    BOUNDARY = "boundary"
    PROJECTED_METRIC_CRS = "projected_metric_crs"


@dataclass(frozen=True)
class _RuleFacts:
    requires: tuple[_Fact, ...] = ()
    optional_requires: tuple[_Fact, ...] = ()
    produces: tuple[_Fact, ...] = ()


@dataclass(frozen=True)
class _RuleHeader:
    rule_id: str
    severity: Severity
    suggested_action: str


@dataclass(frozen=True)
class _RuleType[C: DataclassInstance]:
    name: str
    configuration: type[C]
    unknown_field: _Rejection
    facts: Callable[[C], _RuleFacts]
    evaluate: Callable[[_RuleRun, C], None]
    # The planner prefixes the Rule Type name, so equal keys collide only within one type.
    repeated_selector: Callable[[C], tuple[str, ...]] | None = None
    needs: frozenset[_ContractNeed] = frozenset()
    specifications: tuple[tuple[str, _Specification], ...] = field(
        init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        object.__setattr__(self, "specifications", configuration_specifications(self.configuration))


@dataclass(frozen=True)
class _DeclaredRule[C: DataclassInstance]:
    header: _RuleHeader
    rule_type: _RuleType[C]
    configuration: C
