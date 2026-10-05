from __future__ import annotations

from enum import StrEnum


class Verdict(StrEnum):
    """Compliance conclusion for a completed Validation Result."""

    PASS = "pass"
    FAIL = "fail"
