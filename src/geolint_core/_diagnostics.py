from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import NoReturn

from geolint_core._errors import ContractValidationError


class _MappingKey(Enum):
    """A mapping key itself, or the value of a key that is not a scalar."""

    KEY = "<key>"


# Key texts are user-supplied, so a source path is named against the schema before it
# is shown.
_SourcePath = tuple[str | int | _MappingKey, ...]


@dataclass(frozen=True)
class _Diagnostic:
    code: str
    path: str
    message: str

    def as_mapping(self) -> Mapping[str, object]:
        return MappingProxyType(
            {
                "code": self.code,
                "path": self.path,
                "message": self.message,
            }
        )


def _raise_contract_error(diagnostics: Iterable[_Diagnostic]) -> NoReturn:
    deterministic = tuple(
        diagnostic.as_mapping()
        for diagnostic in sorted(diagnostics, key=lambda item: (item.path, item.code))
    )
    raise ContractValidationError(
        "contract_validation_failed",
        "Validation Contract is structurally or semantically invalid.",
        details={
            "schema_version": 1,
            "diagnostics": deterministic,
        },
    )
