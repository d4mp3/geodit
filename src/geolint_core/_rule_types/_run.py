from __future__ import annotations

from collections.abc import Callable, Hashable, Iterator, Mapping
from typing import TYPE_CHECKING, Any, cast

from geolint_core._facts import _crs_present_fact, _Fact, _geometry_usable_fact
from geolint_core._rule_types._rule_type import _RuleType
from geolint_core._validation_contract._needs import BOUNDARY, EXPECTED_CRS, _ContractNeed

if TYPE_CHECKING:
    from geolint_core._dataset import _GeometryColumn, _Layer
    from geolint_core._findings import _FindingHandle, _RuleFindings
    from geolint_core._metering import _RuleMeter
    from geolint_core._validation_contract._boundary import _Boundary
    from geolint_core._validation_result import FindingTarget


class _RunState:
    """State of one Validation Run that Rules of one Rule Type may share."""

    def __init__(self) -> None:
        self.memo: dict[tuple[str, Hashable], object] = {}


class _RuleRun:
    def __init__(
        self,
        *,
        rule_type: _RuleType[Any],
        findings: _RuleFindings,
        prerequisites: tuple[_Fact, ...],
        excluded_features: Mapping[str, frozenset[int]],
        meter: _RuleMeter,
        state: _RunState,
        layers: Mapping[str, _Layer],
        expected_crs: str,
        boundary: _Boundary | None,
    ) -> None:
        self._rule_type = rule_type
        self._findings = findings
        self._prerequisites = prerequisites
        self._excluded_features = excluded_features
        self._meter = meter
        self._state = state
        self._layers = layers
        self._expected_crs = expected_crs
        self._boundary = boundary
        self._emitted: list[tuple[FindingTarget, _FindingHandle]] = []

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
    def spatial_candidate_pair_allowance(self) -> int:
        """How many more candidate pairs this Rule may charge before a limit fails it."""

        return self._meter.spatial_candidate_pair_allowance

    def charge_spatial_candidate_pairs(self, count: int) -> Iterator[int]:
        """Charge a batch of candidate pairs and return their positions to work through."""

        return self._meter.charge_spatial_candidate_pairs(count)

    def charge_feature_work(self) -> None:
        """Charge work on a feature beyond what `eligible_features` charges for it."""

        self._meter.charge_feature_work()

    @property
    def emitted(self) -> tuple[tuple[FindingTarget, _FindingHandle], ...]:
        return tuple(self._emitted)

    def eligible_features(self, layer: str) -> Iterator[int]:
        excluded = self._excluded_features.get(layer, frozenset())
        for feature_index in range(self._layers[layer].feature_count):
            if feature_index in excluded:
                continue
            self._meter.charge_feature_work()
            yield feature_index

    def emit(
        self,
        target: FindingTarget,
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
