from __future__ import annotations

from time import monotonic

from geolint_core._execution_profile import ExecutionControl
from geolint_core._technical_failure import TechnicalFailure


class _ExecutionGuard:
    def __init__(self, control: ExecutionControl) -> None:
        self._deadline = monotonic() + control.max_elapsed_seconds
        self._cancellation_token = control.cancellation_token

    def check(self) -> None:
        if monotonic() >= self._deadline:
            raise TechnicalFailure(
                "validation_deadline_exceeded",
                "Validation exceeded its execution deadline.",
            )
        if self._cancellation_token is not None and self._cancellation_token.is_cancelled():
            raise TechnicalFailure(
                "validation_cancelled",
                "Validation was cancelled.",
            )
