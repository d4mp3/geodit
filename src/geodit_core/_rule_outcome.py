from __future__ import annotations

from enum import StrEnum


class RuleOutcomeStatus(StrEnum):
    """Execution status for one declared Rule."""

    COMPLETED = "completed"
    NOT_EVALUATED = "not_evaluated"
