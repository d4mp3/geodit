"""Reject environment drift before accepting reviewed Linux golden evidence.

With --engine-build-drift, --engine-version-drift or --native-stack-drift, instead prove
locally that every golden differs from current output only in engine build identity,
only in the engine version and its build identity, or only in native stack versions;
--write then recertifies only that kind of drift.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from geodit_core import ExecutionControl, serialize_validation_result_json
from support.validation import validate

if TYPE_CHECKING:
    from identity_drift import DriftKind, DriftProof

ROOT = Path(__file__).resolve().parent
CERTIFICATION = ROOT / "corpus" / "json_v1" / "manifest.json"
CONFORMANCE = ROOT / "conformance" / "v1" / "cases.json"
# Prose and informational references to the certified identity that no proof covers.
MANUAL_REVIEW = (
    ROOT.parent / "docs" / "linux-certification.md",
    ROOT.parent / "user-docs" / "getting-started" / "index.md",
    ROOT.parent / "user-docs" / "understanding-results" / "index.md",
    ROOT / "stress_reference.json",
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--certification", type=Path, default=CERTIFICATION)
    parser.add_argument("--conformance", type=Path, default=CONFORMANCE)
    parser.add_argument("--report", type=Path)
    # One kind per proof keeps every recertification down to a single reviewed cause.
    drift = parser.add_mutually_exclusive_group()
    drift.add_argument(
        "--engine-build-drift",
        dest="drift",
        action="store_const",
        const="engine_build",
        help="Prove that goldens differ from current output only in engine build identity.",
    )
    drift.add_argument(
        "--engine-version-drift",
        dest="drift",
        action="store_const",
        const="engine_version",
        help="Prove that goldens differ from current output only in the engine version "
        "and the build identity it changes.",
    )
    drift.add_argument(
        "--native-stack-drift",
        dest="drift",
        action="store_const",
        const="native_stack",
        help="Prove that goldens differ from current output only in native stack versions.",
    )
    parser.add_argument(
        "--write",
        action="store_true",
        help="With a drift mode, rewrite only that kind of identity field.",
    )
    args = parser.parse_args()
    if args.write and args.drift is None:
        parser.error(
            "--write requires --engine-build-drift, --engine-version-drift or --native-stack-drift"
        )
    if args.drift is not None:
        return _recertify(
            args.drift,
            args.certification,
            args.conformance,
            args.report or Path(f"reports/{args.drift.replace('_', '-')}-drift.json"),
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
        result = validate(
            (CERTIFICATION.parent / "point.gpkg").read_bytes(),
            (CERTIFICATION.parent / "pass.yml").read_bytes(),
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


def _recertify(
    kind: DriftKind, certification: Path, conformance: Path, report: Path, *, write: bool
) -> int:
    # Imported lazily so the CI certification check stays independent of the CLI adapter.
    from identity_drift import DRIFT_LABELS, prove_identity_drift

    label = DRIFT_LABELS[kind]
    scope = {
        "engine_build": "build-identity-only",
        "engine_version": "engine-version-only",
        "native_stack": "native-stack-only",
    }[kind]
    proof = prove_identity_drift(kind, certification, conformance)
    rewritten = proof.write() if write and proof.passed else []
    evidence = {
        "mode": f"{kind}_drift",
        "status": "passed" if proof.passed else "failed",
        "write": write,
        "rewritten": [str(path) for path in rewritten],
        **proof.evidence(),
    }
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(evidence, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    if not proof.passed:
        print(
            f"{label.capitalize()} drift proof failed; {scope} recertification cannot "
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
        print(f"Recertified {label} in {len(rewritten)} files; evidence: {report}")
    else:
        print(
            f"{label.capitalize()} drift proof passed: only {label} differs in "
            f"{len(proof.changes)} fields; evidence: {report}"
        )
    for path in _stale_references(proof):
        print(f"Review by hand, it still names the certified identity: {path}")
    return 0


def _stale_references(proof: DriftProof) -> list[Path]:
    certified, observed = proof.certified or {}, proof.observed or {}
    replaced = [value for name, value in certified.items() if observed.get(name) != value]
    return [
        path
        for path in MANUAL_REVIEW
        if path.is_file() and any(value in path.read_text(encoding="utf-8") for value in replaced)
    ]


if __name__ == "__main__":
    raise SystemExit(main())
