"""Publish artifacts through the public core when a test needs only the Findings GeoPackage."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from geolint_core import ValidationResult, plan_publication, publish_validation_result


def publish_findings_geopackage(
    result: ValidationResult, destination: Path, *, replace: bool = False
) -> None:
    """Publish the Findings GeoPackage, discarding the canonical JSON it is published with."""

    plan = plan_publication(BytesIO(), findings_destination=destination, replace=replace)
    publish_validation_result(plan, result)
