from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from geolint_core._publication import CommitState

ArtifactKind = Literal["validation_result_json", "findings_geopackage"]


class _StructuredPublicError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: Mapping[str, object] | None = None,
    ) -> None:
        super().__init__(message)
        self._code = code
        self._message = message
        # Defensive copy + MappingProxyType guarantees deep immutability across public boundaries.
        self._details = MappingProxyType(dict(details or {}))

    @property
    def code(self) -> str:
        return self._code

    @property
    def message(self) -> str:
        return self._message

    @property
    def details(self) -> Mapping[str, object]:
        return self._details


class InvalidValidationRequestError(ValueError, _StructuredPublicError):
    """The Python caller supplied invalid values to the public boundary."""


class ContractValidationError(_StructuredPublicError):
    """Validation Contract bytes were structurally or semantically invalid."""


class ArtifactGenerationError(_StructuredPublicError):
    """A completed Validation Result could not be projected into an artifact.

    A failure while publishing carries the commit state, also stated in its details; a failure
    before publication started, such as an unsafe destination found while planning, carries none.
    """

    def __init__(
        self,
        code: str,
        message: str,
        *,
        artifact_kind: ArtifactKind,
        commit_state: CommitState | None = None,
        details: Mapping[str, object] | None = None,
    ) -> None:
        if artifact_kind not in ("validation_result_json", "findings_geopackage"):
            raise ValueError("Artifact kind is unsupported.")
        facts = dict(details or {})
        if commit_state is not None:
            facts.update(
                verdict=commit_state.verdict.value,
                json_committed=commit_state.json_committed,
                findings_committed=commit_state.findings_committed,
            )
        super().__init__(code, message, details=facts)
        self._artifact_kind = artifact_kind
        self._commit_state = commit_state

    @property
    def artifact_kind(self) -> str:
        return self._artifact_kind

    @property
    def commit_state(self) -> CommitState | None:
        return self._commit_state
