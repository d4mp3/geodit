"""Reject environment drift before accepting reviewed Linux golden evidence.

With --engine-build-drift, instead prove locally that every golden differs from
current output only in engine build identity; --write then recertifies only it.
"""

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
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--certification", type=Path, default=CERTIFICATION)
    parser.add_argument("--conformance", type=Path, default=CONFORMANCE)
    parser.add_argument("--report", type=Path)
    parser.add_argument(
        "--engine-build-drift",
        action="store_true",
        help="Prove that goldens differ from current output only in engine build identity.",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="With --engine-build-drift, rewrite only the build-identity fields.",
    )
    args = parser.parse_args()
    if args.write and not args.engine_build_drift:
        parser.error("--write requires --engine-build-drift")
    if args.engine_build_drift:
        return _recertify_engine_build(
            args.certification,
            args.conformance,
            args.report or Path("reports/engine-build-drift.json"),
            write=args.write,
        )
    args.report = args.report or Path("reports/linux-certification.json")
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


def _recertify_engine_build(
    certification: Path, conformance: Path, report: Path, *, write: bool
) -> int:
    # Imported lazily so the CI certification check stays independent of the CLI adapter.
    from engine_build_drift import prove_engine_build_drift

    proof = prove_engine_build_drift(certification, conformance)
    rewritten = proof.write() if write and proof.passed else []
    evidence = {
        "mode": "engine_build_drift",
        "status": "passed" if proof.passed else "failed",
        "write": write,
        "rewritten": [str(path) for path in rewritten],
        **proof.evidence(),
    }
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(evidence, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    if not proof.passed:
        print(
            "Engine build drift proof failed; build-identity-only recertification cannot "
            "accept these differences:\n" + "\n".join(proof.diagnostics),
            file=sys.stderr,
        )
        if write:
            print("No golden or certified manifest was changed.", file=sys.stderr)
        print(
            f"Evidence: {report}. Restore the previous behaviour or follow deliberate "
            "recertification in docs/linux-certification.md.",
            file=sys.stderr,
        )
        return 1
    if write:
        print(f"Recertified engine build identity in {len(rewritten)} files; evidence: {report}")
    else:
        print(
            f"Engine build drift proof passed: only engine build identity differs in "
            f"{len(proof.changes)} fields; evidence: {report}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
