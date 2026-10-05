"""Run isolated public-surface ceiling evidence and report calibration drift."""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import traceback
from dataclasses import asdict, replace
from pathlib import Path
from subprocess import TimeoutExpired, run
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Any

from geolint_core import (
    ExecutionProfile,
    TechnicalFailure,
    serialize_validation_result_json,
)
from stress_cases import COMPACT_LIMITS, PER_ITEM_LIMITS, ROOT, generate_workload
from support.validation import validate, validate_through_core_and_cli

REFERENCE = Path(__file__).with_name("stress_reference.json")


def peak_rss_bytes() -> int | None:
    if sys.platform != "linux":
        return None
    import resource

    return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss) * 1024


def memory_bytes() -> int | None:
    if sys.platform != "linux":
        return None
    return int(os.sysconf("SC_PHYS_PAGES")) * int(os.sysconf("SC_PAGE_SIZE"))


def check_ceiling(name: str, tier: str) -> dict[str, object]:
    started = perf_counter()
    profile = ExecutionProfile.default()
    baseline = profile.resource_budget
    limit = getattr(baseline, name) if tier == "full" else COMPACT_LIMITS[name]
    with TemporaryDirectory(prefix="geolint-stress-") as directory:
        workload = generate_workload(Path(directory), name, limit)
        # Isolate this ceiling: some generated GPKGs necessarily exceed the source cap.
        budget = replace(
            baseline, max_source_bytes=max(baseline.max_source_bytes, len(workload.package))
        )
        if tier == "compact" and name in PER_ITEM_LIMITS:
            # A compact total sits below the baseline per-item limit, which must not exceed it.
            per_item = PER_ITEM_LIMITS[name]
            budget = replace(budget, **{per_item: COMPACT_LIMITS[per_item]})
        results = []
        for ceiling in (limit + 1, limit):
            result = validate_through_core_and_cli(
                workload.package,
                workload.contract,
                resource_budget=replace(budget, **{name: ceiling}),
                execution_control=profile.execution_control,
            )
            assert len(result.findings) == workload.finding_count
            assert all(outcome.status == "completed" for outcome in result.rule_outcomes)
            results.append(serialize_validation_result_json(result))
        assert results[0] == results[1]
        try:
            validate_through_core_and_cli(
                workload.package,
                workload.contract,
                resource_budget=replace(budget, **{name: limit - 1}),
                execution_control=profile.execution_control,
            )
        except TechnicalFailure as error:
            assert (error.code, error.details) == (
                "validation_work_limit_exceeded",
                {"limit": name, "configured_value": limit - 1},
            )
        else:
            raise AssertionError(f"{name} accepted a workload one above its ceiling")
        return {
            "name": name,
            "tier": tier,
            "workload_quantity": limit,
            "source_bytes": len(workload.package),
            "resource_budget_at_equality": asdict(replace(budget, **{name: limit})),
            "checks": ["below", "at", "above", "sufficient_budget_invariance"],
            "status": "passed",
            "elapsed_seconds": perf_counter() - started,
            "peak_rss_bytes": peak_rss_bytes(),
        }


def environment_report() -> dict[str, Any]:
    reference = json.loads(REFERENCE.read_bytes())
    report: dict[str, Any] = {
        "schema_version": 1,
        "profile_name": reference["profile_name"],
        "profile_matches_reference": False,
        "reference_environment": reference["reference_environment"],
        "reference_source": reference["source"],
        "environment": {
            "logical_cpu_count": os.cpu_count(),
            "affinity_cpu_count": len(os.sched_getaffinity(0))
            if hasattr(os, "sched_getaffinity")
            else None,
            "memory_bytes": memory_bytes(),
            "platform": platform.platform(),
            "storage": "unmeasured",
        },
        "compatibility_manifest": None,
        "native_stack_drift": None,
        "measurements_policy": "informational_no_sla",
    }
    try:
        profile = ExecutionProfile.default()
        deadline = profile.execution_control.max_elapsed_seconds
        report["execution_control"] = {"max_elapsed_seconds": deadline}
        report["profile_matches_reference"] = (
            asdict(profile.resource_budget) == reference["resource_budget"]
            and deadline == reference["max_elapsed_seconds"]
        )
        result = validate(
            (ROOT / "packages" / "baseline.gpkg").read_bytes(),
            (ROOT / "contracts" / "reference.yml").read_bytes(),
            resource_budget=profile.resource_budget,
            execution_control=profile.execution_control,
        )
        manifest = json.loads(serialize_validation_result_json(result))["provenance"][
            "compatibility_manifest"
        ]
        report["compatibility_manifest"] = manifest
        report["compatibility_fingerprint"] = result.provenance.compatibility_fingerprint
        report["native_stack_drift"] = {
            section: {"reference": reference[section], "actual": manifest[section]}
            for section in ("python", "platform", "native_stack")
            if reference[section] != manifest[section]
        }
    except Exception as error:
        report["environment_error"] = {
            "code": getattr(error, "code", type(error).__name__),
            "message": str(error),
        }
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tier", choices=("compact", "full"), default="full")
    parser.add_argument("--case", choices=tuple(COMPACT_LIMITS))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.worker:
        assert args.case is not None
        try:
            observation = check_ceiling(args.case, args.tier)
        except Exception:
            observation = {"name": args.case, "status": "failed", "error": traceback.format_exc()}
        args.output.write_text(json.dumps(observation, indent=2) + "\n")
        return 0 if observation["status"] == "passed" else 1

    report = environment_report()
    if "environment_error" in report:
        report.update(tier=args.tier, cases=[], logical_checks="failed")
        args.output.write_text(json.dumps(report, indent=2) + "\n")
        return 1
    cases = []
    with TemporaryDirectory(prefix="geolint-stress-reports-") as directory:
        for name in [args.case] if args.case else COMPACT_LIMITS:
            output = Path(directory) / f"{name}.json"
            try:
                completed = run(
                    [
                        sys.executable,
                        str(Path(__file__).resolve()),
                        "--worker",
                        "--tier",
                        args.tier,
                        "--case",
                        name,
                        "--output",
                        str(output),
                    ],
                    capture_output=True,
                    check=False,
                    timeout=2_400,
                )
            except TimeoutExpired:
                cases.append({"name": name, "status": "failed", "error": "Worker timed out"})
                print(f"{name}: failed (worker timeout)", flush=True)
                continue
            observation = (
                json.loads(output.read_bytes())
                if output.exists()
                else {
                    "name": name,
                    "status": "failed",
                    "error": completed.stderr.decode(errors="replace"),
                }
            )
            if completed.returncode:
                observation["status"] = "failed"
            cases.append(observation)
            print(f"{name}: {observation['status']}", flush=True)
    passed = report["profile_matches_reference"] and all(
        case["status"] == "passed" for case in cases
    )
    report.update(tier=args.tier, cases=cases, logical_checks="passed" if passed else "failed")
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
