"""Prove that every golden differs from current output only in engine build identity."""

from __future__ import annotations

import json
import os
from copy import deepcopy
from dataclasses import asdict, dataclass, field, replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Literal

from click.testing import CliRunner, Result

from geolint_cli.main import click_cli
from geolint_core import (
    ContractValidationError,
    ExecutionControl,
    ResourceBudget,
    RuleOutcomeStatus,
    TechnicalFailure,
    ValidationResult,
    serialize_validation_result_json,
)
from gpkg_inspector import inspect_findings
from support.artifacts import publish_findings_geopackage
from support.validation import validate

# Every place the build identity appears inside Result Provenance. Rewriting is
# confined to these members and to the recorded hashes computed from them.
IDENTITY_FIELDS: tuple[tuple[tuple[str, ...], Literal["build", "fingerprint"]], ...] = (
    (("compatibility_manifest", "engine", "build_content_sha256"), "build"),
    (("engine_build_sha256",), "build"),
    (("compatibility_fingerprint",), "fingerprint"),
)
# Positions in the inspected `validation_result` row that derive from build identity.
RESULT_HASH_CELL, FINGERPRINT_CELL, PROVENANCE_CELL = 4, 9, 10


@dataclass(frozen=True)
class Identity:
    build_content_sha256: str
    compatibility_fingerprint: str

    def value(self, kind: Literal["build", "fingerprint"]) -> str:
        return self.build_content_sha256 if kind == "build" else self.compatibility_fingerprint


@dataclass(frozen=True)
class Rewrite:
    proven: bytes
    recertified: bytes


@dataclass
class DriftProof:
    certified: Identity | None = None
    observed: Identity | None = None
    changes: list[dict[str, str]] = field(default_factory=list)
    diagnostics: list[str] = field(default_factory=list)
    rewrites: dict[Path, Rewrite] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return not self.diagnostics

    def write(self) -> list[Path]:
        pending = {
            path: rewrite
            for path, rewrite in self.rewrites.items()
            if rewrite.recertified != rewrite.proven
        }
        # A golden edited after the proof would otherwise be overwritten unproven.
        for path, rewrite in pending.items():
            if path.read_bytes() != rewrite.proven:
                raise RuntimeError(f"{path} changed after the proof; nothing was written.")
        # Staging every file first keeps an I/O failure from leaving a partial recertification.
        staged = {path: path.with_name(f".{path.name}.recertified") for path in pending}
        try:
            for path, temporary in staged.items():
                temporary.write_bytes(pending[path].recertified)
        except BaseException:
            for temporary in staged.values():
                temporary.unlink(missing_ok=True)
            raise
        for path, temporary in staged.items():
            os.replace(temporary, path)
        return list(staged)

    def evidence(self) -> dict[str, Any]:
        return {
            "certified_identity": asdict(self.certified) if self.certified else None,
            "observed_identity": asdict(self.observed) if self.observed else None,
            "changes": self.changes,
            "diagnostics": self.diagnostics,
        }


def prove_engine_build_drift(certification_path: Path, conformance_path: Path) -> DriftProof:
    proof = DriftProof()
    try:
        _Prover(proof, certification_path, conformance_path).prove()
    except Exception as error:
        proof.diagnostics.append(
            f"Engine build drift could not be proven: {type(error).__name__}: {error}"
        )
    if not proof.passed:
        proof.rewrites.clear()
    return proof


class _Prover:
    def __init__(self, proof: DriftProof, certification_path: Path, conformance_path: Path) -> None:
        self.proof = proof
        self.certification_path = certification_path
        self.conformance_path = conformance_path
        self.canonical_root = certification_path.parent
        self.conformance_root = conformance_path.parent
        self.gpkg_path = certification_path.parent.parent / "gpkg_v2.json"
        self.certification = self._load_rewritable(certification_path)
        self.conformance = self._load_rewritable(conformance_path)
        self.gpkg = self._load_rewritable(self.gpkg_path)
        self.certified = Identity(
            self.certification["certified_manifest"]["engine"]["build_content_sha256"],
            self.certification["certified_compatibility_fingerprint"],
        )
        proof.certified = self.certified
        self.observed: Identity | None = None
        self.observed_manifest: dict[str, Any] = {}
        self.scratch = TemporaryDirectory()

    def prove(self) -> None:
        with self.scratch:
            self._prove_canonical_corpus()
            self._prove_conformance_corpus()
            self._prove_certified_manifests()
        for path, document in (
            (self.certification_path, self.certification),
            (self.conformance_path, self.conformance),
            (self.gpkg_path, self.gpkg),
        ):
            self._stage(path, _formatted(document))

    def _prove_canonical_corpus(self) -> None:
        package = self.canonical_root / "point.gpkg"
        self._check_input(
            self.certification_path,
            "$.dataset_artifact_sha256",
            self.certification["dataset_artifact_sha256"],
            package,
        )
        for case, recorded in self.certification["cases"].items():
            label = f"$.cases.{case}"
            contract = self.canonical_root / f"{case}.yml"
            self._check_input(
                self.certification_path,
                f"{label}.contract_sha256",
                recorded["contract_sha256"],
                contract,
            )
            result = validate(
                package.read_bytes(),
                contract.read_bytes(),
                execution_control=ExecutionControl(10),
            )
            observed = serialize_validation_result_json(result)
            outcome = {
                "verdict": result.verdict.value,
                "findings_total": len(result.findings),
                "rules_not_evaluated": _not_evaluated(result),
            }
            self._compare(
                self.certification_path,
                {key: recorded.get(key) for key in outcome},
                outcome,
                label,
            )
            certified_hash = recorded["result_sha256"]
            self._prove_result_json(
                self.canonical_root / f"{case}.json",
                observed,
                self.certification_path,
                recorded,
                "result_sha256",
                f"{label}.result_sha256",
            )
            self._prove_canonical_findings(case, result, certified_hash, observed)

    def _prove_canonical_findings(
        self, case: str, result: ValidationResult, certified_hash: str, observed: bytes
    ) -> None:
        actual = self._inspect(result)
        for key in ("table_names", "columns", "constraints"):
            self._compare(self.gpkg_path, self.gpkg[key], actual[key], f"$.{key}")
        self._compare(
            self.gpkg_path,
            self.gpkg["artifact_schema_version"],
            actual["result"][0][1],
            "$.artifact_schema_version",
        )
        recorded = self.gpkg["cases"][case]
        self._compare(
            self.gpkg_path,
            recorded["findings"],
            [_finding_projection(row) for row in actual["rows"]],
            f"$.cases.{case}.findings",
        )
        self._replace_recorded(
            self.gpkg_path,
            recorded,
            "result_sha256",
            certified_hash,
            _hash(observed),
            f"$.cases.{case}.result_sha256",
        )

    def _prove_conformance_corpus(self) -> None:
        for case in self.conformance["cases"]:
            label = f"$.cases[{case['id']}]"
            package = self.conformance_root / case["package"]["path"]
            contract = self.conformance_root / case["contract"]["path"]
            for key, path in (("package", package), ("contract", contract)):
                self._check_input(
                    self.conformance_path, f"{label}.{key}.sha256", case[key]["sha256"], path
                )
            overrides = case.get("budget_overrides", {})
            budget = replace(ResourceBudget.phase01_local_v1(), **overrides)
            limits = [
                item for key, value in overrides.items() for item in ("--limit", f"{key}={value}")
            ]
            expected = case["expected"]
            if expected["family"] == "result":
                self._prove_result_case(package, contract, budget, limits, expected, label)
            else:
                self._prove_failure_case(package, contract, budget, limits, expected, label)

    def _prove_result_case(
        self,
        package: Path,
        contract: Path,
        budget: ResourceBudget,
        limits: list[str],
        expected: dict[str, Any],
        label: str,
    ) -> None:
        result = validate(
            package.read_bytes(),
            contract.read_bytes(),
            resource_budget=budget,
            execution_control=ExecutionControl(10),
        )
        observed = serialize_validation_result_json(result)
        cli = _invoke_cli(package, contract, limits)
        if cli.stdout_bytes != observed:
            self._diagnose(self.conformance_path, f"{label}: CLI output differs from the core.")
        outcome: dict[str, Any] = {
            "exit_code": cli.exit_code,
            "verdict": result.verdict.value,
            "finding_rule_ids": [finding.rule_id for finding in result.findings],
            "target_kinds": [
                finding["target"]["kind"] for finding in json.loads(observed)["findings"]
            ],
            "severities": [finding.severity.value for finding in result.findings],
            "not_evaluated": _not_evaluated(result),
        }
        if "not_evaluated_roots" in expected:
            outcome["not_evaluated_roots"] = {
                rule_outcome.rule_id: list(rule_outcome.root_blocking_finding_ids)
                for rule_outcome in result.rule_outcomes
                if rule_outcome.status is RuleOutcomeStatus.NOT_EVALUATED
            }
        self._compare(
            self.conformance_path,
            {key: expected.get(key) for key in outcome},
            outcome,
            f"{label}.expected",
        )
        certified_hash = expected["json_sha256"]
        self._prove_result_json(
            self.conformance_root / expected["json"],
            observed,
            self.conformance_path,
            expected,
            "json_sha256",
            f"{label}.expected.json_sha256",
        )
        self._prove_findings_geopackage(
            self.conformance_root / expected["findings"], result, certified_hash, observed
        )

    def _prove_failure_case(
        self,
        package: Path,
        contract: Path,
        budget: ResourceBudget,
        limits: list[str],
        expected: dict[str, Any],
        label: str,
    ) -> None:
        core_code = None
        try:
            validate(
                package.read_bytes(),
                contract.read_bytes(),
                resource_budget=budget,
                execution_control=ExecutionControl(10),
            )
        except (ContractValidationError, TechnicalFailure) as error:
            core_code = error.code
        cli = _invoke_cli(package, contract, [*limits, "--error-format", "json"])
        self._compare(
            self.conformance_path,
            {key: expected.get(key) for key in ("exit_code", "code")},
            {"exit_code": cli.exit_code, "code": core_code},
            f"{label}.expected",
        )
        golden_path = self.conformance_root / expected["diagnostic"]
        golden = golden_path.read_bytes()
        if _hash(golden) != expected["diagnostic_sha256"]:
            self._diagnose(
                self.conformance_path,
                f"{label}.expected.diagnostic_sha256 does not match {golden_path} bytes.",
            )
        self._compare(golden_path, json.loads(golden), json.loads(cli.stderr_bytes), "$")

    def _prove_result_json(
        self,
        golden_path: Path,
        observed: bytes,
        manifest_path: Path,
        recorded: dict[str, Any],
        hash_key: str,
        hash_label: str,
    ) -> None:
        golden = golden_path.read_bytes()
        identity = self._observe(observed)
        candidate = json.loads(golden)
        for members, kind in IDENTITY_FIELDS:
            container = candidate["provenance"]
            for member in members[:-1]:
                container = container[member]
            if container.get(members[-1]) == self.certified.value(kind):
                container[members[-1]] = identity.value(kind)
        if self._compare(golden_path, candidate, json.loads(observed), "$"):
            return
        # The structural comparison cannot see formatting; the byte proof can.
        if _substitute(golden, self.certified, identity) != observed:
            self._diagnose(golden_path, "bytes differ beyond the build-identity fields.")
            return
        self._record_identity(golden_path, "$.provenance", identity)
        self._stage(golden_path, observed)
        self._replace_recorded(
            manifest_path, recorded, hash_key, _hash(golden), _hash(observed), hash_label
        )

    def _prove_findings_geopackage(
        self, golden_path: Path, result: ValidationResult, certified_hash: str, observed: bytes
    ) -> None:
        golden = self._load_rewritable(golden_path)
        identity = self._observe(observed)
        candidate = deepcopy(golden)
        row = candidate["result"][0]
        if row[RESULT_HASH_CELL] == certified_hash:
            row[RESULT_HASH_CELL] = _hash(observed)
        if row[FINGERPRINT_CELL] == self.certified.compatibility_fingerprint:
            row[FINGERPRINT_CELL] = identity.compatibility_fingerprint
        provenance = _substitute(row[PROVENANCE_CELL].encode("utf-8"), self.certified, identity)
        if provenance is not None:
            row[PROVENANCE_CELL] = provenance.decode("utf-8")
        if self._compare(golden_path, candidate, self._inspect(result), "$"):
            return
        self._record(
            golden_path, f"$.result[0][{RESULT_HASH_CELL}]", certified_hash, _hash(observed)
        )
        self._record(
            golden_path,
            f"$.result[0][{FINGERPRINT_CELL}]",
            self.certified.compatibility_fingerprint,
            identity.compatibility_fingerprint,
        )
        self._record_identity(golden_path, f"$.result[0][{PROVENANCE_CELL}]", identity)
        self._stage(golden_path, _formatted(candidate))

    def _prove_certified_manifests(self) -> None:
        observed = self.observed
        if observed is None:
            self._diagnose(self.certification_path, "no certified case produced a result.")
            return
        certified = self.certification["certified_manifest"]
        candidate = deepcopy(certified)
        candidate["engine"]["build_content_sha256"] = observed.build_content_sha256
        self._compare(
            self.certification_path, candidate, self.observed_manifest, "$.certified_manifest"
        )
        self._replace_recorded(
            self.certification_path,
            certified["engine"],
            "build_content_sha256",
            self.certified.build_content_sha256,
            observed.build_content_sha256,
            "$.certified_manifest.engine.build_content_sha256",
        )
        for path, document, key in (
            (self.certification_path, self.certification, "certified_compatibility_fingerprint"),
            (self.conformance_path, self.conformance, "certified_fingerprint"),
        ):
            self._replace_recorded(
                path,
                document,
                key,
                self.certified.compatibility_fingerprint,
                observed.compatibility_fingerprint,
                f"$.{key}",
            )

    def _inspect(self, result: ValidationResult) -> dict[str, Any]:
        destination = Path(self.scratch.name) / "findings.gpkg"
        publish_findings_geopackage(result, destination, replace=True)
        # The JSON round-trip matches the committed manifests, which store tuples as lists.
        inspected: dict[str, Any] = json.loads(json.dumps(inspect_findings(destination)))
        return inspected

    def _observe(self, canonical: bytes) -> Identity:
        provenance = json.loads(canonical)["provenance"]
        identity = Identity(
            provenance["engine_build_sha256"], provenance["compatibility_fingerprint"]
        )
        if self.observed is None:
            self.observed = self.proof.observed = identity
            self.observed_manifest = provenance["compatibility_manifest"]
        elif identity != self.observed:
            raise RuntimeError("Current results disagree about the engine build identity.")
        return identity

    def _check_input(self, manifest_path: Path, label: str, recorded: str, path: Path) -> None:
        if _hash(path.read_bytes()) != recorded:
            self._diagnose(manifest_path, f"{label} does not match the bytes of {path}.")

    def _compare(self, path: Path, golden: Any, observed: Any, root: str) -> list[str]:
        differences = _differences(golden, observed, root)
        for difference in differences:
            self._diagnose(path, difference)
        return differences

    def _replace_recorded(
        self, path: Path, document: dict[str, Any], key: str, old: str, new: str, label: str
    ) -> None:
        if document[key] != old:
            self._diagnose(path, f"{label} is {document[key]}, not the certified {old}.")
            return
        document[key] = new
        self._record(path, label, old, new)

    def _record_identity(self, path: Path, root: str, identity: Identity) -> None:
        for members, kind in IDENTITY_FIELDS:
            self._record(
                path, ".".join((root, *members)), self.certified.value(kind), identity.value(kind)
            )

    def _record(self, path: Path, label: str, old: str, new: str) -> None:
        if old != new:
            self.proof.changes.append(
                {"file": str(path), "field": label, "certified": old, "observed": new}
            )

    def _stage(self, path: Path, recertified: bytes) -> None:
        rewrite = Rewrite(path.read_bytes(), recertified)
        if self.proof.rewrites.setdefault(path, rewrite) != rewrite:
            self._diagnose(path, "cases sharing this golden produced different output.")

    def _load_rewritable(self, path: Path) -> Any:
        raw = path.read_bytes()
        document = json.loads(raw)
        if _formatted(document) != raw:
            self._diagnose(path, "cannot be rewritten without reformatting unrelated content.")
        return document

    def _diagnose(self, path: Path, message: str) -> None:
        self.proof.diagnostics.append(f"{path}: {message}")


def _invoke_cli(package: Path, contract: Path, options: list[str]) -> Result:
    return CliRunner().invoke(
        click_cli, ["validate", str(package), "--contract", str(contract), *options]
    )


def _substitute(golden: bytes, certified: Identity, observed: Identity) -> bytes | None:
    # Canonical JSON escapes quotes inside strings, so `"key":"value"` can only be a
    # member. Requiring exactly one match refuses any ambiguous rewrite.
    for members, kind in IDENTITY_FIELDS:
        member = f'"{members[-1]}":"{certified.value(kind)}"'.encode()
        if golden.count(member) != 1:
            return None
        golden = golden.replace(member, f'"{members[-1]}":"{observed.value(kind)}"'.encode())
    return golden


def _differences(golden: Any, observed: Any, path: str) -> list[str]:
    if isinstance(golden, dict) and isinstance(observed, dict):
        differences = []
        for key in sorted(golden.keys() | observed.keys()):
            member = f"{path}.{key}"
            if key not in observed:
                differences.append(f"{member} is missing from current output.")
            elif key not in golden:
                differences.append(f"{member} is new in current output.")
            else:
                differences.extend(_differences(golden[key], observed[key], member))
        return differences
    if isinstance(golden, list) and isinstance(observed, list):
        differences = [
            difference
            for index, (expected, actual) in enumerate(zip(golden, observed, strict=False))
            for difference in _differences(expected, actual, f"{path}[{index}]")
        ]
        if len(golden) != len(observed):
            differences.append(
                f"{path} has {len(observed)} items in current output, {len(golden)} in golden."
            )
        return differences
    # Python equality conflates true with 1 and 1 with 1.0; the JSON goldens keep them apart.
    if type(golden) is not type(observed) or golden != observed:
        return [f"{path} differs: golden {_brief(golden)}, current {_brief(observed)}."]
    return []


def _finding_projection(row: list[Any]) -> dict[str, Any]:
    # gpkg_v2.json records only this projection of each inspected `findings` row:
    # identity columns, target and details JSON, and the point without its srs_id.
    return {
        "finding_id": row[1],
        "rule_id": row[2],
        "severity": row[3],
        "target": json.loads(row[10]),
        "details": json.loads(row[11]),
        "point": row[-1][1:] if row[-1] is not None else None,
    }


def _not_evaluated(result: ValidationResult) -> int:
    return sum(
        outcome.status is RuleOutcomeStatus.NOT_EVALUATED for outcome in result.rule_outcomes
    )


def _formatted(document: Any) -> bytes:
    return (json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _brief(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= 120 else f"{text[:117]}..."


def _hash(content: bytes) -> str:
    return f"sha256:{sha256(content).hexdigest()}"
