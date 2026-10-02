from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from geolint_core import ResourceBudget
from geolint_core._dataset import _LayerSnapshot
from geolint_core._execution import _ExecutionGuard


@dataclass(frozen=True)
class _DatasetArtifactAdapter:
    format: str
    # A cheap signature check only: content that matches but cannot be read must still
    # raise its own Technical Failure from `read`, not fall through to another adapter.
    recognizes: Callable[[bytes], bool]
    read: Callable[[bytes, ResourceBudget, _ExecutionGuard | None], tuple[_LayerSnapshot, ...]]
