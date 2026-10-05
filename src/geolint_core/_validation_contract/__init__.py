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
    def content_sha256(self) -> str:
        """The SHA-256 of the exact bytes loaded, as Result Provenance records it."""

        return self._content_sha256

    @property
    def contract_id(self) -> str:
        return self._contract.contract_id

    @property
    def contract_version(self) -> str:
        return self._contract.contract_version

    @property
    def schema_version(self) -> int:
        return self._contract.schema_version

    @property
    def expected_crs(self) -> str:
        return self._contract.expected_crs

    @property
    def rule_types(self) -> Mapping[str, str]:
        """Map each declared Rule identifier to its Rule Type, in declaration order."""

        return MappingProxyType(
            {rule.header.rule_id: rule.rule_type.name for rule in self._contract.rules}
        )
