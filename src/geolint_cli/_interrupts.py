from __future__ import annotations

import signal
from collections.abc import Iterator
from contextlib import contextmanager
from types import FrameType

from geolint_core import CancellationToken


class _InterruptToken:
    cancelled = False

    def is_cancelled(self) -> bool:
        return self.cancelled


@contextmanager
def cancellation_on_interrupt() -> Iterator[CancellationToken]:
    """Record SIGINT on a cancellation token instead of raising KeyboardInterrupt."""

    token = _InterruptToken()

    def record_interrupt(_signum: int, _frame: FrameType | None) -> None:
        token.cancelled = True

    previous_handler = signal.signal(signal.SIGINT, record_interrupt)
    try:
        yield token
    finally:
        signal.signal(signal.SIGINT, previous_handler)
