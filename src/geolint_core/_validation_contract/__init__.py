from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING

# The package root re-exports this type eagerly; importing contract parsing at runtime
# would load YAML and every Rule Type module on `import geolint_core`.
if TYPE_CHECKING:
    from geolint_core._validation_contract._plan import _RulePlan
    from geolint_core._validation_contract._schema import _ValidationContract


@dataclass(frozen=True, eq=False)
class ValidationContract:
    """A checked Validation Contract with its Rule plan, made by load_validation_contract."""

    _contract: _ValidationContract = field(repr=False)
    _plan: _RulePlan = field(repr=False)
    _content_sha256: str = field(repr=False)

    @property
    def rule_types(self) -> Mapping[str, str]:
        """Map each declared Rule identifier to its Rule Type, in declaration order."""

        return MappingProxyType(
            {rule.header.rule_id: rule.rule_type.name for rule in self._contract.rules}
        )
