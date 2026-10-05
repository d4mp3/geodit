from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from geolint_core._dataset import _Layer
from geolint_core._metering import _Meter


@dataclass(frozen=True)
class _DatasetArtifactAdapter:
    format: str
    # A cheap signature check only: content that matches but cannot be read must still
    # raise its own Technical Failure from `read`, not fall through to another adapter.
    recognizes: Callable[[bytes], bool]
    read: Callable[[bytes, _Meter], tuple[_Layer, ...]]
