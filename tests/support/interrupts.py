"""Standard input that delivers a real SIGINT while the CLI reads it."""

from __future__ import annotations

import io
import signal


class InterruptingStdin(io.BytesIO):
    """Raises SIGINT on the first non-empty read, as Ctrl+C during capture would."""

    def read(self, size: int | None = -1) -> bytes:
        # Click probes binary streams with read(0), which must not count as capture.
        if size != 0:
            signal.raise_signal(signal.SIGINT)
        return super().read(size)
