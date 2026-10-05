from __future__ import annotations

from collections.abc import Callable, Hashable, Iterator, Mapping
from typing import TYPE_CHECKING, Any, cast

from geolint_core._execution_profile import ResourceBudget
from geolint_core._facts import _crs_present_fact, _Fact, _geometry_usable_fact
from geolint_core._rule_types._rule_type import _RuleType
from geolint_core._technical_failure import TechnicalFailure
from geolint_core._validation_contract._needs import BOUNDARY, EXPECTED_CRS, _ContractNeed

if TYPE_CHECKING:
    from geolint_core._dataset import _GeometryColumn, _Layer
    from geolint_core._execution import _ExecutionGuard
    from geolint_core._findings import _FindingHandle, _FindingTarget, _RuleFindings
    from geolint_core._validation_contract._boundary import _Boundary


class _RunState:
    """State of one Validation Run that Rules of one Rule Type may share."""

    def __init__(self) -> None:
        self.memo: dict[tuple[str, Hashable], object] = {}
        self.spatial_candidate_pairs = 0


class _SpatialPairMeter:
    def __init__(self, state: _RunState, resource_budget: ResourceBudget) -> None:
        self._state = state
        self._per_rule_limit = resource_budget.max_spatial_candidate_pairs_per_rule
        self._total_limit = resource_budget.max_total_spatial_candidate_pairs
        self._rule_pairs = 0

    @property
    def remaining(self) -> int:
        return min(
            self._per_rule_limit - self._rule_pairs,
            self._total_limit - self._state.spatial_candidate_pairs,
        )

    def charge(self, pairs: int) -> None:
        # Pairs are charged to the run total before the limits are checked, so the
        # Technical Failure fires on the batch that crosses either limit.
        self._state.spatial_candidate_pairs += pairs
        if (
            self._rule_pairs + pairs > self._per_rule_limit
            or self._state.spatial_candidate_pairs > self._total_limit
        ):
            raise TechnicalFailure(
                "validation_work_limit_exceeded",
                "Validation exceeds the configured spatial candidate-pair limit.",
            )
        self._rule_pairs += pairs


class _RuleRun:
    def __init__(
        self,
        *,
        rule_type: _RuleType[Any],
        findings: _RuleFindings,
        prerequisites: tuple[_Fact, ...],
        excluded_features: Mapping[str, frozenset[int]],
        guard: _ExecutionGuard | None,
        state: _RunState,
        layers: Mapping[str, _Layer],
        expected_crs: str,
        boundary: _Boundary | None,
        resource_budget: ResourceBudget,
    ) -> None:
        self._rule_type = rule_type
        self._findings = findings
        self._prerequisites = prerequisites
        self._excluded_features = excluded_features
        self._guard = guard
        self._state = state
        self._layers = layers
        self._expected_crs = expected_crs
        self._boundary = boundary
        self._resource_budget = resource_budget
        self._spatial_pairs: _SpatialPairMeter | None = None
        self._emitted: list[tuple[_FindingTarget, _FindingHandle]] = []

    @property
    def layers(self) -> Mapping[str, _Layer]:
        return self._layers

    @property
    def expected_crs(self) -> str:
        self._require_need(EXPECTED_CRS)
        return self._expected_crs

    @property
    def boundary(self) -> _Boundary:
        self._require_need(BOUNDARY)
        if self._boundary is None:
            raise AssertionError("the Boundary need guarantees a Boundary")
        return self._boundary

    def geometry(self, layer: str) -> _GeometryColumn:
        """The Layer's geometry, guaranteed by the usable-geometry fact the Rule requires.

        Every eligible feature has a geometry.
        """

        self._require_fact(_geometry_usable_fact(layer))
        geometry = self._layers[layer].geometry
        if geometry is None:
            raise AssertionError("the geometry-usable fact guarantees a geometry column")
        return geometry

    def crs(self, layer: str) -> str:
        """The Layer's usable CRS, guaranteed by the CRS-present fact the Rule requires."""

        self._require_fact(_crs_present_fact(layer))
        geometry = self._layers[layer].geometry
        if geometry is None or geometry.crs is None:
            raise AssertionError("the CRS-present fact guarantees a CRS")
        return geometry.crs

    @property
    def spatial_pairs(self) -> _SpatialPairMeter:
        if self._spatial_pairs is None:
            self._spatial_pairs = _SpatialPairMeter(self._state, self._resource_budget)
        return self._spatial_pairs

    @property
    def emitted(self) -> tuple[tuple[_FindingTarget, _FindingHandle], ...]:
        return tuple(self._emitted)

    def eligible_features(self, layer: str) -> Iterator[int]:
        excluded = self._excluded_features.get(layer, frozenset())
        for feature_index in range(self._layers[layer].feature_count):
            if feature_index in excluded:
                continue
            self.check_interruption()
            yield feature_index

    def check_interruption(self) -> None:
        if self._guard is not None:
            self._guard.check()

    def emit(
        self,
        target: _FindingTarget,
        message: str,
        details: dict[str, object],
        diagnostic_point: tuple[float, float] | None = None,
        *,
        sort_key: tuple[bytes, ...] | None = None,
    ) -> None:
        """Emit a Finding; its target decides what it does to the facts this Rule produces.

        - A Finding on a fact's own target (the Layer for a Layer fact, the field for a
          field-present fact) blocks that fact. Every Rule requiring it is not evaluated
          and names this Finding as its root.
        - A Finding on a feature of a fact's Layer excludes that feature. Rules requiring
          the fact still run, on the remaining features only.
        - A Finding on any other target leaves the facts available.
        """

        handle = self._findings.emit(target, message, details, diagnostic_point, sort_key=sort_key)
        self._emitted.append((target, handle))

    def memoised[T](self, key: Hashable, compute: Callable[[], T]) -> T:
        namespaced = (self._rule_type.name, key)
        if namespaced not in self._state.memo:
            self._state.memo[namespaced] = compute()
        return cast(T, self._state.memo[namespaced])

    def _require_need(self, need: _ContractNeed) -> None:
        if need not in self._rule_type.needs:
            raise AssertionError(f"{self._rule_type.name} does not declare the {need.name} need")

    def _require_fact(self, fact: _Fact) -> None:
        if fact not in self._prerequisites:
            raise AssertionError(f"{self._rule_type.name} does not require the {fact.kind} fact")
