from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from geolint_core._facts import _Fact, _FactKind, _field_fact, _layer_fact
from geolint_core._severity import Severity
from geolint_core._validation_contract._needs import _ContractNeed
from geolint_core._validation_contract._specification import (
    _ConfigurationSpecification,
    _FieldRole,
    _LayerRole,
    _Name,
    _NameList,
    _NameRole,
    _Rejection,
    configuration_specifications,
)

if TYPE_CHECKING:
    from _typeshed import DataclassInstance

    from geolint_core._rule_types._run import _RuleRun

_PRESENCE_KINDS: Final = frozenset({_FactKind.LAYER_PRESENT, _FactKind.FIELD_PRESENT})


@dataclass(frozen=True)
class _RuleFacts:
    requires: tuple[_Fact, ...] = ()
    optional_requires: tuple[_Fact, ...] = ()
    produces: tuple[_Fact, ...] = ()


@dataclass(frozen=True)
class _FactKinds:
    """The facts a Rule declares about each Layer its configuration references.

    Presence is derived from the configuration roles: a Rule requires every Layer and field
    it references, unless it produces their presence itself, which only presence kinds in
    `produces` declare.
    """

    requires: tuple[_FactKind, ...] = ()
    optional_requires: tuple[_FactKind, ...] = ()
    produces: tuple[_FactKind, ...] = ()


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
    evaluate: Callable[[_RuleRun, C], None]
    fact_kinds: _FactKinds = _FactKinds()
    needs: frozenset[_ContractNeed] = frozenset()
    specifications: tuple[tuple[str, _ConfigurationSpecification], ...] = field(
        init=False, repr=False, compare=False
    )
    roles: Mapping[str, _NameRole | None] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        specifications = configuration_specifications(self.configuration)
        object.__setattr__(self, "specifications", specifications)
        object.__setattr__(
            self,
            "roles",
            MappingProxyType(
                {
                    name: specification.role
                    if isinstance(specification, _Name | _NameList)
                    else None
                    for name, specification in specifications
                }
            ),
        )
        layer_names = {
            name
            for name, specification in specifications
            if isinstance(specification, _Name) and isinstance(specification.role, _LayerRole)
        }
        for name, specification in specifications:
            role = self.roles[name]
            if isinstance(role, _FieldRole) and role.layer not in layer_names:
                raise ValueError(f"{self.name} {name} must name its Layer by a single Layer name")
            # A selector compares exact names, which a list Rules may split cannot provide.
            if isinstance(specification, _NameList) and role is not None and role.target:
                raise ValueError(f"{self.name} {name} is a name list and cannot identify a target")
        if _PRESENCE_KINDS.intersection(
            self.fact_kinds.requires + self.fact_kinds.optional_requires
        ):
            raise ValueError(f"{self.name} must leave required presence to its roles")

    def repeated_selector(self, configuration: C) -> tuple[str, ...] | None:
        """The names identifying the Rule's target, or None when no name identifies it.

        The planner prefixes the Rule Type name, so equal keys collide only within one type.
        """

        selector = tuple(
            getattr(configuration, name)
            for name, role in self.roles.items()
            if role is not None and role.target
        )
        return selector or None

    def facts(self, configuration: C) -> _RuleFacts:
        kinds = self.fact_kinds
        requires: list[_Fact] = []
        optional_requires: list[_Fact] = []
        produces: list[_Fact] = []
        # Each reference contributes its facts together, and a Layer referenced twice
        # contributes them twice, as the order of prerequisite diagnostics depends on both.
        for layer, fields in self._references(configuration):
            presence = (_layer_fact(layer), *(_field_fact(layer, name) for name in fields))
            requires.extend(fact for fact in presence if fact.kind not in kinds.produces)
            requires.extend(_Fact(kind, (layer,)) for kind in kinds.requires)
            optional_requires.extend(_Fact(kind, (layer,)) for kind in kinds.optional_requires)
            produces.extend(fact for fact in presence if fact.kind in kinds.produces)
            produces.extend(
                _Fact(kind, (layer,)) for kind in kinds.produces if kind not in _PRESENCE_KINDS
            )
        return _RuleFacts(tuple(requires), tuple(optional_requires), tuple(produces))

    def layers(self, configuration: C) -> tuple[str, ...]:
        """The Layers the configuration references, which are the only Layers a Rule reads."""

        return tuple(dict.fromkeys(layer for layer, _ in self._references(configuration)))

    def _references(self, configuration: C) -> Iterator[tuple[str, tuple[str, ...]]]:
        """Every referenced Layer with the fields referenced on it, in declaration order."""

        for name, role in self.roles.items():
            if not isinstance(role, _LayerRole):
                continue
            fields = tuple(
                field_name
                for referencing, field_role in self.roles.items()
                if isinstance(field_role, _FieldRole) and field_role.layer == name
                for field_name in _names(getattr(configuration, referencing))
            )
            for layer in _names(getattr(configuration, name)):
                yield layer, fields


def _names(value: str | tuple[str, ...]) -> tuple[str, ...]:
    return (value,) if isinstance(value, str) else value


@dataclass(frozen=True)
class _DeclaredRule[C: DataclassInstance]:
    header: _RuleHeader
    rule_type: _RuleType[C]
    configuration: C
