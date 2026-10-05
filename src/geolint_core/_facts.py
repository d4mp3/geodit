"""Fact kinds, provider resolution for planning, and settlement during evaluation."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Final, Protocol

from geolint_core._findings import (
    _FeatureTarget,
    _FieldTarget,
    _FindingHandle,
    _FindingTarget,
    _LayerTarget,
)


class _FactKind(StrEnum):
    LAYER_PRESENT = "layer_present"
    FIELD_PRESENT = "field_present"
    CRS_PRESENT = "crs_present"
    CRS_MATCHES = "crs_matches"
    GEOMETRY_USABLE = "geometry_usable"
    GEOMETRY_VALID = "geometry_valid"
    COORDINATE_IN_RANGE = "coordinate_in_range"


@dataclass(frozen=True, order=True)
class _Fact:
    kind: _FactKind
    selectors: tuple[str, ...]

    @property
    def layer(self) -> str:
        return self.selectors[0]

    @property
    def own_target(self) -> _FindingTarget:
        """The target whose Findings block this fact."""

        return _OWN_TARGETS[self.kind](self)


def _layer_target(fact: _Fact) -> _FindingTarget:
    return _LayerTarget(fact.layer)


def _field_target(fact: _Fact) -> _FindingTarget:
    return _FieldTarget(fact.layer, fact.selectors[1])


# The settlement rule of every fact kind, as `_RuleRun.emit` documents it for Rule Type
# authors: only the target named here blocks the fact.
_OWN_TARGETS: Final[Mapping[_FactKind, Callable[[_Fact], _FindingTarget]]] = MappingProxyType(
    {
        _FactKind.LAYER_PRESENT: _layer_target,
        _FactKind.FIELD_PRESENT: _field_target,
        _FactKind.CRS_PRESENT: _layer_target,
        _FactKind.CRS_MATCHES: _layer_target,
        _FactKind.GEOMETRY_USABLE: _layer_target,
        _FactKind.GEOMETRY_VALID: _layer_target,
        _FactKind.COORDINATE_IN_RANGE: _layer_target,
    }
)


def _layer_fact(layer: str) -> _Fact:
    return _Fact(_FactKind.LAYER_PRESENT, (layer,))


def _field_fact(layer: str, field: str) -> _Fact:
    return _Fact(_FactKind.FIELD_PRESENT, (layer, field))


def _crs_present_fact(layer: str) -> _Fact:
    return _Fact(_FactKind.CRS_PRESENT, (layer,))


def _crs_matches_fact(layer: str) -> _Fact:
    return _Fact(_FactKind.CRS_MATCHES, (layer,))


def _geometry_usable_fact(layer: str) -> _Fact:
    return _Fact(_FactKind.GEOMETRY_USABLE, (layer,))


def _geometry_valid_fact(layer: str) -> _Fact:
    return _Fact(_FactKind.GEOMETRY_VALID, (layer,))


def _coordinate_range_fact(layer: str) -> _Fact:
    return _Fact(_FactKind.COORDINATE_IN_RANGE, (layer,))


def _spatial_requirements(layer: str) -> tuple[_Fact, ...]:
    return (
        _layer_fact(layer),
        _crs_matches_fact(layer),
        _geometry_usable_fact(layer),
        _geometry_valid_fact(layer),
    )


class _Provider(Protocol):
    @property
    def produces(self) -> tuple[_Fact, ...]: ...

    @property
    def is_blocking(self) -> bool: ...


# Generic over the provider so that planning, which imports this module, keeps its own
# planned Rule type.
class _FactProviders[P: _Provider]:
    """The declared Rules providing each fact, in declaration order."""

    def __init__(self, rules: Iterable[P]) -> None:
        providers: defaultdict[_Fact, list[P]] = defaultdict(list)
        for rule in rules:
            for fact in rule.produces:
                providers[fact].append(rule)
        self._providers = {fact: tuple(rules) for fact, rules in providers.items()}

    def of(self, fact: _Fact) -> tuple[P, ...]:
        return self._providers.get(fact, ())

    def by_fact(self) -> Iterator[tuple[_Fact, tuple[P, ...]]]:
        """Every provided fact with its providers, in fact order."""

        return iter(sorted(self._providers.items(), key=lambda item: item[0]))

    def bound_optional(self, optional_requires: tuple[_Fact, ...]) -> tuple[_Fact, ...]:
        """The optional requirements that bind, each to its one blocking provider.

        Any other optional requirement is dropped rather than diagnosed, so the Rule runs
        without it.
        """

        return tuple(
            fact
            for fact in optional_requires
            if len(providers := self.of(fact)) == 1 and providers[0].is_blocking
        )


@dataclass(frozen=True)
class _Availability:
    roots: tuple[_FindingHandle, ...] = ()
    excluded_features: tuple[int, ...] = ()


class _FactSettlement:
    """The facts settled so far in one Validation Run."""

    def __init__(self) -> None:
        self._facts: dict[_Fact, _Availability] = {}

    def roots(self, prerequisites: tuple[_Fact, ...]) -> tuple[_FindingHandle, ...]:
        """The Findings blocking any of the prerequisites; none means all are available."""

        return tuple(
            dict.fromkeys(root for fact in prerequisites for root in self._facts[fact].roots)
        )

    def excluded_features(self, prerequisites: tuple[_Fact, ...]) -> Mapping[str, frozenset[int]]:
        excluded: defaultdict[str, set[int]] = defaultdict(set)
        for fact in prerequisites:
            excluded[fact.layer].update(self._facts[fact].excluded_features)
        return {layer: frozenset(indexes) for layer, indexes in excluded.items()}

    def withhold(self, produces: tuple[_Fact, ...], roots: tuple[_FindingHandle, ...]) -> None:
        """Settle the facts of a Rule that was not evaluated, blocked by its own roots."""

        for fact in produces:
            self._facts[fact] = _Availability(roots=roots)

    def settle(
        self,
        produces: tuple[_Fact, ...],
        emitted: tuple[tuple[_FindingTarget, _FindingHandle], ...],
    ) -> None:
        """Settle the facts of a completed Rule from the Findings it emitted."""

        for fact in produces:
            self._facts[fact] = _Availability(
                roots=tuple(handle for target, handle in emitted if target == fact.own_target),
                excluded_features=tuple(
                    dict.fromkeys(
                        target.index
                        for target, _ in emitted
                        if isinstance(target, _FeatureTarget) and target.layer == fact.layer
                    )
                ),
            )
