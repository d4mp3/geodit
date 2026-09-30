"""Reject environment drift before accepting reviewed Linux golden evidence."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from geolint_core import (
    ExecutionControl,
    ResourceBudget,
    serialize_validation_result_json,
    validate_delivery_package,
)

ROOT = Path(__file__).resolve().parent
CERTIFICATION = ROOT / "corpus" / "json_v1" / "manifest.json"
CONFORMANCE = ROOT / "conformance" / "v1" / "cases.json"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--certification", type=Path, default=CERTIFICATION)
    parser.add_argument("--conformance", type=Path, default=CONFORMANCE)
    parser.add_argument("--report", type=Path, default=Path("reports/linux-certification.json"))
    args = parser.parse_args()
    evidence: dict[str, Any] = {"status": "failed", "diagnostics": []}
    diagnostics: list[str] = evidence["diagnostics"]
    try:
        certification = json.loads(args.certification.read_text(encoding="utf-8"))
        conformance = json.loads(args.conformance.read_text(encoding="utf-8"))
        evidence["expected_manifest"] = certification["certified_manifest"]
        evidence["expected_fingerprint"] = certification["certified_compatibility_fingerprint"]
        evidence["conformance_fingerprint"] = conformance["certified_fingerprint"]
        result = validate_delivery_package(
            (CERTIFICATION.parent / "point.gpkg").read_bytes(),
            (CERTIFICATION.parent / "pass.yml").read_bytes(),
            resource_budget=ResourceBudget.phase01_local_v1(),
            execution_control=ExecutionControl(10),
        )
        observed = json.loads(serialize_validation_result_json(result))["provenance"][
            "compatibility_manifest"
        ]
        fingerprint = result.provenance.compatibility_fingerprint
        evidence["observed_manifest"] = observed
        evidence["observed_fingerprint"] = fingerprint
        if observed != evidence["expected_manifest"]:
            diagnostics.append(
                "Observed compatibility manifest differs from reviewed certification."
            )
        if fingerprint != evidence["expected_fingerprint"]:
            diagnostics.append(
                "Observed fingerprint differs from the canonical JSON certification."
            )
        if fingerprint != evidence["conformance_fingerprint"]:
            diagnostics.append(
                "Observed fingerprint differs from the normative corpus certification."
            )
        if observed["platform"] != {
            "os_family": "Linux",
            "machine": "x86_64",
            "byte_order": "little",
        }:
            diagnostics.append("Certification requires Linux x86_64 little-endian.")
    except Exception as error:
        diagnostics.append(f"Certification could not be verified: {type(error).__name__}: {error}")

    if not diagnostics:
        evidence["status"] = "passed"
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(evidence, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    if diagnostics:
        print("Linux certification failed:\n" + "\n".join(diagnostics), file=sys.stderr)
        print(
            f"Compare expected and observed values in {args.report}. "
            "Restore the locked certified environment or follow reviewed recertification in "
            "docs/linux-certification.md; semantic-only checks cannot certify this build.",
            file=sys.stderr,
        )
        return 1
    print(f"Linux certification passed: {fingerprint}; evidence: {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
