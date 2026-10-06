# Phase 01 acceptance audit

Audit date: 2026-09-30. Specification: [#18](https://github.com/d4mp3/geolint/issues/18).
Audit ticket: [#44](https://github.com/d4mp3/geolint/issues/44).
Selected candidate: `722b37ce18924708e02283dc29bd4bacedfe712b` on
`audit/phase-01` ([PR #50](https://github.com/d4mp3/geolint/pull/50)).
Original audit: `f4830b1253b79ac3e2458d9ae962fb51de1d5b67`.
The audit changes documentation only; it does not recertify a changed engine.

**The selected candidate passes Phase 01 acceptance for editable consumers.**
All five discrepancies from the original audit are resolved by inspected
execution evidence. The required Linux and portability PR checks and the full
scheduled-class workflow are green on this same candidate. This documentation
update does not change engine source, reviewed inputs or certified outputs.
Acceptance is specific to the selected SHA and compatibility boundary below;
a later candidate must pass its own gate. A closed ticket alone is not evidence.

## Evidence ledger

| ID | Evidence and boundary |
| --- | --- |
| E1 | Original local Linux quality gate: `uv run pre-commit run --all-files`, including Ruff, strict Mypy and the entire then-current pytest suite; all hooks passed on 2026-09-30. |
| E2 | [Portability run 36723355217](https://github.com/d4mp3/geolint/actions/runs/36723355217), push of the original audit SHA: both required jobs succeeded. Downloaded JUnit and artifacts were inspected; each job ran 42 tests with zero failures, errors or skips. |
| E3 | [Stress run 36725713202](https://github.com/d4mp3/geolint/actions/runs/36725713202), manually dispatched on the original audit SHA: all fourteen full-ceiling jobs passed; public behavior failed (395 passed, 1 failed). Logs, JUnit and all fourteen JSON reports were downloaded and inspected. Historical negative evidence, superseded by E9. |
| E4 | At the original audit, `main` protection required `portability-macos-arm64` and `portability-windows-x86_64`, required PRs and applied to administrators. Linux quality was not a required check; E8 records the corrected live configuration. |
| E5 | Public reference execution matches the certified Linux fingerprint `ed2f4eab8d3888dcb04e2b6c2e5c8240ec1d03084602cce068d2a81b8d448570`; engine build `sha256:aecab4dc1a8c85ec32f78a52d1edd5f3b1002c12213dd792045b3764decd1357`. |
| E6 | Source inspection of package-root API, private ingestion, Rule plan, execution context, provenance and artifact writers. Inspection is identified explicitly where no dedicated behavioral probe exists. |
| E7 | Issue #49 follow-up: eight compact public-seam isolation/environment tests pass locally on Linux, including twelve installed CLI executions across three hash seeds and two required locales. See [bounded evidence](determinism-evidence.md) for schedules, native perturbations, artifact comparisons and limitations. Core source, build identity and certified outputs are unchanged. |
| E8 | Selected candidate `722b37ce18924708e02283dc29bd4bacedfe712b`: [certified Linux PR run 36779681914](https://github.com/d4mp3/geolint/actions/runs/36779681914) passed 412 tests; [portability PR run 36779683168](https://github.com/d4mp3/geolint/actions/runs/36779683168) passed 42 tests on each platform, all with zero failures/errors/skips. Downloaded JUnit, Linux certification, platform manifests and four installed-CLI JSON/GeoPackage execution pairs per platform were inspected. Live protection still requires all three checks and includes administrators; retained candidate evidence accompanies E9. Earlier #48 evidence is retained in [the Linux certification documentation](linux-certification.md#verified-pr-and-protection-evidence). |
| E9 | [Scheduled-class run 36780440702](https://github.com/d4mp3/geolint/actions/runs/36780440702), manually dispatched on the selected candidate: certified public behavior passed all 412 tests with zero failures/errors/skips, and all fourteen full-ceiling jobs passed. Downloaded certification, JUnit and every ceiling report were inspected. Run/job/artifact identities, observed manifests, boundary results, measurements and freshly inspected branch protection are retained in [the candidate release-gate evidence](evidence/issue44-release-gate.json). |

E2 artifacts include truthful platform/native manifests and two installed CLI
executions of each of four cases (both format baselines, endpoint FAIL and CRS
FAIL). Complete JSON bytes agree within each environment; logical GeoPackage
semantics agree with the reviewed corpus. Cross-platform bytes are not compared.
E8 rechecks those obligations on the selected candidate: sixteen normative-case
manifest files per platform report the actual platform/native stack, and four
installed-CLI execution pairs have equal JSON bytes and logically equal
GeoPackages under the independent inspector. Pytest's duplicate `current`
directory aliases are excluded from these counts.

### Original audit and producer resolution

E1 passed every configured hook. Its actual public reference manifest matches
the certified Linux environment (E5), so its conditional golden assertions
execute rather than falling back to semantic comparison.

E3 passed Ruff and strict Mypy and ran all 396 tests without skips; 395 passed.
`test_committed_generators_reproduce_inputs_on_certified_stack` failed because
`build_packages.py --check` reported `Package differs from reviewed fixture:
baseline.zip`. This is a reproducibility discrepancy even though existing
immutable input hashes and canonical output goldens passed. The same test
passes locally in E1. Issue #47 subsequently established that ambient stock
zlib and Homebrew zlib-ng produced different raw deflate streams with identical
member contents and metadata. The [producer diagnosis](phase01-package-producer.md)
records the differential comparison and pinned compressor fix. Reviewed input
hashes, result goldens and engine source are unchanged (D5).

### Selected-candidate scheduled-class results

E9 passed blocking certification and every configured quality hook, including
the entire 412-test compact suite with required Linux goldens. Its fourteen
full-ceiling reports cover exactly the fourteen `ResourceBudget` fields at the
immutable profile's declared quantities. E8 independently passed the PR gate
and both required portability checks on this same SHA.

Every full-ceiling report declares `logical_checks: passed`,
`profile_matches_reference: true`, `measurements_policy: informational_no_sla`,
and successful `below`, `at`, `above`, `sufficient_budget_invariance` checks.

| Full generated ceiling | Verified workload quantity |
| --- | ---: |
| Source bytes | 157,286,400 |
| Archive entries | 256 |
| Expanded archive bytes | 629,145,600 |
| Layers | 32 |
| Fields per layer | 128 |
| Features per layer | 500,000 |
| Total features | 1,000,000 |
| Coordinates per feature | 250,000 |
| Total coordinates | 10,000,000 |
| Variable-width bytes per value | 1,048,576 |
| Total variable-width bytes | 268,435,456 |
| Findings | 100,000 |
| Spatial candidate pairs per Rule | 2,000,000 |
| Total spatial candidate pairs | 5,000,000 |

Quantities are isolated, with required companion-limit overrides reported in
each artifact. These reports prove logical boundaries through core and CLI,
not a combined maximum workload or a performance SLA.

All fourteen E9 reports match E5 and report no native-stack drift. The hosted
workers report two logical/affinity CPUs and 8,322,928,640–8,328,302,592 bytes
of installed RAM, with storage unmeasured. This differs from the accepted four-CPU,
8-GiB available-memory, local-SSD reference class; installed RAM is not
available RAM. The original calibration started with 6,041,657,344 bytes
available. Neither these observations nor the successful ceilings recalibrate
the immutable profile.

## Evidence vocabulary

Paths below are relative to the repository root. `C` denotes the 23 immutable
cases in [`cases.json`](../tests/conformance/v1/cases.json), executed by
`tests/test_conformance_corpus.py::test_normative_case_through_public_core_and_real_cli`.
`A` denotes [`adapter_matrix.json`](../tests/conformance/v1/adapter_matrix.json),
executed by `tests/test_conformance_adapter.py`. `J` denotes
`tests/test_canonical_json_goldens.py`; `G` denotes
`tests/test_findings_geopackage.py` plus the independent `tests/gpkg_inspector.py`.
All named test files are included in the selected candidate's E8/E9 quality
jobs; E8 portability runs the bounded documented subset, and E9 adds full
generated ceilings. A test citation states the evidence
to check, not an independent claim that every CI policy is satisfied.

## User stories

Story numbers are exactly those in #18. Shared evidence is intentional: the
real CLI and public core use the same inputs and expected results.

| Story | Observable requirement | Evidence |
| --- | --- | --- |
| 1 | Local GeoPackage validation | C `baseline_gpkg`; A; installed CLI artifact test |
| 2 | Same validation model for Shapefile ZIP | C `baseline_zip`; `test_conformance_corpus.py` baseline format-equivalence test; `test_adapter_conformance.py` |
| 3 | Content detection rather than extension | `test_shapefile_zip_ingestion.py` renamed-format CLI tests; `test_public_validation_boundary.py` |
| 4 | Severity-derived Verdict | C `duplicate_id`, `missing_layer_critical`; `test_required_layers_validation.py` |
| 5 | PASS permits info and warning | C `missing_layer_info`, `missing_layer_warning`; J `nonblocking` |
| 6 | Exact Rule and target identity | C layer, field, feature cases; G `dataset`-target schema probe |
| 7 | Concrete messages and remediation | C complete JSON and Findings manifests; `test_unique_values_validation.py` |
| 8 | Safe spatial diagnostic locations | `test_geometry_validation.py`, `test_unique_values_validation.py`, G |
| 9 | Unlocatable Findings remain rows | C `null_line`, `mismatched_crs`; G null geometry |
| 10 | Bounded terminal summary and output pointer | `test_cli_presentation.py::test_status_previews_at_most_ten_blocking_findings` |
| 11 | Optional GIS artifact for both formats | C baseline artifacts; installed CLI both-artifacts test; E8 |
| 12 | Empty artifact for clean PASS | C both baselines; G |
| 13 | Canonical stdout without prose | A; J; `test_cli_validation.py` |
| 14 | Atomic JSON file publication | `test_cli_artifact_publication.py` exact-byte and install-failure tests |
| 15 | Existing-output protection and explicit replacement | `test_cli_artifact_publication.py`, G writer failure/replacement |
| 16 | Path and stdin transport | A; `test_cli_validation.py` |
| 17 | Explicit local YAML contract | `test_bootstrap.py`, `test_cli_validation.py`; E6 no publication lookup |
| 18 | Eight stable exit codes | A; `test_cli_presentation.py`, `test_execution_control.py` |
| 19 | Typed machine-readable runtime diagnostics | C failure goldens; `test_cli_presentation.py` |
| 20 | Safe human errors without dependency text | `test_cli_presentation.py::test_runtime_diagnostics_do_not_echo_arbitrary_failure_text` |
| 21 | Immutable calibrated default profile | `test_cli_execution_profile.py`; `test_stress_evidence.py`; E9 |
| 22 | Complete custom profile and overrides | `test_cli_execution_profile.py`; invalid configurations precede reads |
| 23 | Cooperative deadline and cancellation, no partial result | `test_execution_control.py`; real SIGINT and controlled native-read clock |
| 24 | Deterministic JSON in a compatible engine | J; C repeats; `test_result_determinism.py`; E8 |
| 25 | Hash exact input snapshots | C pinned hashes; `test_result_determinism.py` contract-byte-change test |
| 26 | Build and native compatibility evidence | `test_result_determinism.py::test_public_result_has_closed_engine_compatibility_evidence`; E8, E5 |
| 27 | Sufficient budgets and batching preserve results | C sufficient-budget test; `test_endpoint_near_feature.py` batching; E9 |
| 28 | Small synchronous immutable-bytes entrypoint | `src/geolint_core/__init__.py`; `test_public_validation_boundary.py`; C |
| 29 | Immutable public values and typed failures | `test_public_validation_boundary.py` nested immutability; `test_conformance_failures.py` |
| 30 | Core excludes web/storage/workflow dependencies | E6; `pyproject.toml`; public inputs have no transport or workflow objects |
| 31 | Strict contract with deterministic diagnostics | `test_validation_contract_loading.py`, `test_generated_contract_safeguards.py`; display-safe paths and fixed messages in `test_display_safe_contract_diagnostics.py` |
| 32 | Explicit contract and Rule metadata | `test_validation_contract_loading.py`; C `contracts/reference.yml` |
| 33 | Reject unknown fields, YAML features and ambiguous dependencies | `test_validation_contract_loading.py`, `test_rule_dependency_planning.py` |
| 34 | Eleven sealed built-in Rule types | C manifest coverage check; Rule table below; E6 private catalog |
| 35 | Exact names and no source coercion | `test_required_layers_validation.py`, `test_required_columns_validation.py`, `test_field_types_validation.py`, `test_unique_values_validation.py`; `test_geopackage_ingestion.py` OGR type and value reading |
| 36 | Transitive root references for unavailable prerequisites | C CRS cases; J `not_evaluated`; `test_rule_dependency_planning.py` |
| 37 | Feature-local eligibility preserves peers | C `null_line`, `invalid_line`; `test_rule_dependency_planning.py`, spatial tests |
| 38 | Atomic rejection of unreadable or unsafe packages | C failure cases; `test_geopackage_ingestion.py`, `test_shapefile_zip_ingestion.py`, resource tests |
| 39 | Representable violations reach Rules | C field, CRS, null and invalid geometry cases; `test_shapefile_zip_ingestion.py` `.prj` CRS status; `test_geopackage_ingestion.py` CRS and geometry reading |
| 40 | Per-call caches and temporary resources | E7 `test_validation_isolation.py`: overlapping spatial calls, distinct exact candidate ceilings, independent cancellation and observed temporary-directory isolation/cleanup |
| 41 | Canonical order, numbers, text and spatial ties | E7 `test_environmental_determinism.py`; existing Unicode/binary64/order/batching tests; bounded coverage, not exhaustive proof |
| 42 | Artifact generation cannot change Verdict | G; `test_cli_artifact_publication.py::test_findings_failure_preserves_published_json_and_verdict` |
| 43 | Highest public seams prove implementation | C, A, J, G, generated `support/validation.py`; E8 installed CLI |
| 44 | Private tests support rather than replace conformance | C supplemental evidence; ingestion/private kernel tests remain diagnostic support |
| 45 | Linux goldens and required platform smoke | J, C, E8; required certified Linux and both portability checks |
| 46 | Logical GeoPackage comparison | G independent SQLite inspector; C expected Findings manifests |
| 47 | Independent compatibility versions | C README; Validation Contract schema v1, result and artifact schema v2, corpus v1 and named profile; E6 |
| 48 | Reusable worker-adapter oracle | C immutable inputs, hashes, expected families and surfaces; worker itself is out of scope |

## Implementation decisions

Every bold decision heading in #18 has a row, in specification order.

| Decision | Implementation / evidence | Assessment |
| --- | --- | --- |
| Domain boundary | `CONTEXT.md`; package-root API; `pyproject.toml` | Inspected; Local Validation has no Formal Validation authority |
| Public core seam | `load_validation_contract(bytes)`, then `validate_dataset_artifact(bytes, ValidationContract, *, resource_budget, execution_control)`; C | Public behavior covered |
| Public types and failures | Package-root `__all__`; frozen values, enums, tuples, recursive result mapping freezing; public boundary tests | Covered for supported public interfaces |
| Validation Contract schema v1 | Declared contract schema in `_validation_contract/_schema.py`; contract-loading, contract schema and Boundary tests | Covered |
| Rule declaration envelope | Strict type-specific declarations; contract-loading/dependency tests | Covered |
| Restricted YAML and contract safeguards | `_untrusted_yaml.py` gate; nine below/at/above safeguards in `test_generated_contract_safeguards.py`; deep flow and block nesting in `test_contract_yaml_gate.py` | Covered through core and CLI |
| Atomic ingestion | `_ingestion.py`; both ingestion suites and unreadable-layer public probe | Public atomic rejection covered; columnar representation inspected |
| Archive and naming safety | Shapefile archive tests; C unsafe/incomplete cases | Covered |
| No source repair | Exact text/type tests, source order/state diagnostics, CRS tests; E6 | Covered representative cases; no repair path found |
| Sealed Rule engine | `_validation_contract/_plan.py`, per-call `_Meter` and `_RuleRun`; package-root API | Inspected; no public registry or plugin hook |
| Dependencies and execution order | `test_rule_dependency_planning.py`; reversed declaration/reference contract; root and mask probes | Covered |
| Built-in catalog | Eleven types in C; Rule table below | PASS and Finding evidence for every type |
| Spatial semantics | CRS, Boundary and endpoint test files; XY, contact, holes, full target distance, unit conversion, threshold and ties | Covered |
| Finding semantics | C complete JSON/manifests; G; Unicode and typed-value tests | Layer/field/feature generated by Rules; `dataset` target supported by the result schema |
| Rule Outcomes and Verdict | C/J severities, declared order, counts and root references | Covered |
| Failure separation | Public request tests; C failure families; native-fault tests; execution and artifact tests | Covered; no partial result on observed failure |
| Resource Budget | Fourteen limits in public `ResourceBudget`; generated resource and candidate tests; E9 | Compact and full-scale boundary evidence passed on the selected candidate |
| Execution control | `_metering.py`; `test_execution_control.py`, `test_resource_limit_failures.py` | One meter per Validation Run checks every limit, the deadline and cancellation; supervisor owns hard limits |
| Built-in CLI Execution Profile | Core `ExecutionProfile.default()`, the CLI baseline; immutable stress reference | All fourteen values and 600-second deadline compared |
| Determinism boundary | J, C, E7, Unicode/binary64/order and endpoint batching tests | Selected overlap, locale/hash-seed/path/creation/filesystem/layer-discovery/native-candidate perturbations covered; limitations in E7 |
| Result Provenance | `_provenance.py`; public manifest test; E8/E5 | Exact hashes, closed manifest and fingerprint covered; no run metadata |
| Canonical JSON | Public serializer; RFC 8785 numeric/string expectations; J; E8 | Exact Linux goldens required; manifest/fingerprint drift blocks acceptance |
| `findings.gpkg` | Public writer; G schema/constraints/CRS/rows/geometry/result hash | Logical projection covered; no whole-file identity claim |
| Artifact API and lifecycle | Serializer + named writer; stage/verify/install and failure tests | Covered |
| CLI command | `test_bootstrap.py`, A, installed CLI | Full validate/v surface covered; Click choice supersedes original Typer decision via ADR 0001 |
| CLI output behavior | Publication/preflight/status suites, A | Covered; JSON precedes optional GeoPackage |
| CLI error and exit contract | Eight exits in A; structured errors and artifact precedence | Covered; ADR historical exit-2 wording clarified |
| Reference contract | C generic lines/points, EPSG:2180 non-rectangular WKT, all eleven types | Covered; no project-specific acceptance data |
| Implementation sequence | Git history and completed prerequisite issues #19–#43 | Historical delivery ordering; not a runtime acceptance oracle |

### Sealed Rule catalog

All types pass both baseline formats. Each Finding case below also runs through
the public core and real CLI and verifies the complete result and logical artifact.

| Type | Finding case in C | Additional semantics |
| --- | --- | --- |
| `required_layers` | `missing_layer_info`, `missing_layer_warning`, `missing_layer_critical` | Exact names, extra layers, severity-derived Verdict |
| `required_columns` | `missing_column` | Exact fields, extra fields, missing-prerequisite roots |
| `field_types` | `field_type_mismatch` | Eight closed scalar families; no coercion |
| `unique_values` | `duplicate_id` | Every duplicate member, exact values, null policy |
| `crs_present` | `missing_line_crs` | Missing/unusable CRS reaches Rules |
| `crs_matches` | `mismatched_crs` | Semantic equivalence with XY, no reprojection |
| `geometry_not_empty` | `null_line` | Null/empty/missing geometry; eligible peers preserved |
| `geometry_valid` | `invalid_line` | Z/M preserved; invalid observations safely located or null |
| `coordinate_range` | `boundary_narrow` | Every vertex, inclusive BBOX, one observation per feature |
| `within_boundary` | `boundary_wkt` | Covers, contact, polygon holes and escape inside BBOX |
| `endpoint_near_feature` | `endpoint_strict` | Outer endpoints, projected metre conversion, full target geometry, equality/ties/candidate budgets |

## Testing decisions

Every testing bullet in #18 is mapped below, in specification order.

| # | Obligation | Evidence / qualification |
| --- | --- | --- |
| T1 | Observable behavior, failure families, artifacts and compatibility | C, A, J, G and public test suites |
| T2 | Primary public core plus real CLI for every normative case | Every C case declares both surfaces; corpus test invokes both |
| T3 | Separate CLI adapter matrix with real core | A; publication, profile, presentation and signal tests |
| T4 | Independent logical GeoPackage inspector | G and `tests/corpus/gpkg_v2.json` |
| T5 | Versioned pinned corpus and reviewed generators/goldens | C hashes; both generator `--check` tests; J; no automatic golden regeneration |
| T6 | Private/focused probes remain supplemental | C supplemental node IDs and `support/validation.py` |
| T7 | Generated safeguards, budgets, candidate limits, interruption, calibration | Generated contract/resource suites; endpoint and control suites; E9 |
| T8 | Full Rule/severity/target/outcome/spatial shape coverage | Rule table; C all severities and emitted targets; G `dataset`-target support; dependency/CRS/geometry/Boundary/endpoint suites |
| T9 | Both formats, detection, safety, ambiguity, discovered layers, nonconformance | Ingestion suites; C input/result failure boundary |
| T10 | Repeats, budgets, batching, Unicode, binary64, order, hashes, manifests, artifacts | J, C, G, E7, determinism/endpoint suites; selected environmental evidence and logical artifact comparisons |
| T11 | All failure families and contract-first precedence | Public boundary, C `contract_first`, native-fault, control and artifact suites |
| T12 | Every PR runs Linux quality, compact corpus and goldens | E8; required `linux-certified-quality`, locked managed Python and explicit certification enforcement |
| T13 | Scheduled/RC full ceilings; informational timing/RSS | E9 green manual execution of the complete scheduled/RC workflow on the selected candidate; cron and RC-tag triggers inspected, no historical trigger execution claimed |
| T14 | Required macOS/Windows smoke, semantic repeatability | E8; truthful manifests, JUnit, paired JSON and logical artifacts inspected; live required checks reverified in E9 |
| T15 | Each implementation ticket has tests, core/CLI evidence and quality | Aggregate C/A and all focused obligations pass E8/E9 on the selected candidate; historical per-ticket executions are not independently reconstructed |

## Compatibility and editable-consumer destination

### Complete package-root API

The supported imports are exactly the thirty-three names in
`geolint_core.__all__`. No Rule implementation, snapshot, planner, execution
context or CLI service is part of this consumer boundary.

| Public names | Consumer contract / evidence |
| --- | --- |
| `load_validation_contract` | `(validation_contract_bytes: bytes) -> ValidationContract`; bounded by the contract source limits, takes no Execution Control; public contract-loading tests |
| `ValidationContract` | Checked, immutable contract exposing `content_sha256`, `contract_id`, `contract_version`, `schema_version`, `expected_crs` and `rule_types`; reusable across Validation Runs; public contract-loading and request-boundary tests |
| `validate_dataset_artifact` | Synchronous `(dataset_artifact_bytes: bytes, validation_contract: ValidationContract, *, resource_budget: ResourceBudget, execution_control: ExecutionControl) -> ValidationResult`; public request-boundary tests and every C case |
| `serialize_validation_result_json` | `(result: ValidationResult) -> bytes`; complete canonical result, J and C |
| `plan_publication`, `PublicationPlan` | `(json_destination: str \| Path \| BinaryIO, *, findings_destination: str \| Path \| None = None, replace: bool = False, inputs: Iterable[str \| Path] = ()) -> PublicationPlan`; checks every destination before any input is read; `test_artifact_publication.py` |
| `publish_validation_result`, `CommitState` | `(plan: PublicationPlan, result: ValidationResult) -> CommitState`; one serialisation, canonical JSON then the Findings GeoPackage, each staged, synced, verified, re-checked and committed by hard link or atomic replacement; a failure raises `ArtifactGenerationError` carrying the `CommitState`; G, `test_artifact_publication.py` and CLI publication tests |
| `ValidationResult`, `Finding`, `RuleOutcome`, `ResultProvenance`, `ResultSummary` | Frozen typed result values: a typed provenance and summary of counts, tuple collections and recursively frozen Finding details and compatibility manifest; construction rejects a Verdict, summary, Finding count, root-blocking reference or Rule Outcome coverage that contradicts the Findings with `InvalidValidationRequestError`; one result-schema module projects them into canonical JSON and the Findings GeoPackage; public immutability and `test_validation_result_invariants.py` tests, J and G |
| `FindingTarget`, `DatasetTarget`, `LayerTarget`, `FieldTarget`, `FeatureTarget`, `Point`, `SourceType` | A Finding targets the Dataset, a Layer, a field or a feature with its index; diagnostic geometry is a `Point` or `None`; a field's source type in Finding details stays a `SourceType` until projection; Rule Type tests, J and G |
| `Verdict`, `Severity`, `RuleOutcomeStatus` | PASS/FAIL, four severities with `is_blocking`, completed/not-evaluated; public severity tests, C and J |
| `ResourceBudget`, `ExecutionControl`, `CancellationToken`, `ExecutionProfile` | Fourteen positive finite integer limits with each per-item limit no larger than its total, named `phase01_local_v1()` factory, positive finite cooperative deadline and optional `is_cancelled()` signal; `ExecutionProfile.default()` pairs the named budget with the 600-second deadline; request, budget, control and stress tests |
| `InvalidValidationRequestError`, `ContractValidationError`, `TechnicalFailure`, `TechnicalFailureCategory`, `ArtifactGenerationError` | Distinct typed failure families with code, fixed display-safe message and structured details; a Technical Failure also states one category per code, and a limit failure names the exceeded limit and its configured value; `test_technical_failures.py`, public request tests, C failures, budget, native-fault/control/publication tests; artifact error also identifies artifact kind |
| `__version__` | Engine release `0.2.0`; source-content build and compatibility fingerprint are separate provenance identities |

Invalid Python requests fail before validation. A structurally or semantically
invalid Validation Contract fails while loading, before any validation starts;
deadline and cancellation are observed from the start of validation. Input,
engine and interruption failures expose no Validation Result. Artifact
generation consumes a completed result; its failure cannot change the Verdict.
Contract Validation Failure diagnostics are display-safe as the core states them:
paths use only schema-declared names and indexes, with `<field>` for any other
key, and messages are fixed texts. Technical Failure messages are fixed per code
too, and their details carry only display-safe facts, so adapters render both as
stated. CLI exit codes, presentation bounds and filesystem policies belong to the
adapter and are covered separately by A.

### Certified destination

The audited core supports Python 3.14 and the locked environment. Its certified
Linux x86-64 little-endian corpus uses CPython 3.14.5, NumPy 2.5.1,
pyogrio 0.13.0 / GDAL 3.12.4, Shapely 2.1.2 / GEOS 3.13.1 and
pyproj 3.7.2 / PROJ 9.5.1. E8 separately demonstrates macOS arm64 and
Windows x86-64 bounded portability with each platform's actual native manifest.

The byte-identity promise requires identical input snapshots and an identical
engine compatibility fingerprint. A new source build or native stack requires
reviewed recertification; it must not silently rewrite goldens. GeoPackage
equality means schema, CRS, ordered values and geometry, rather than SQLite file
bytes. No performance SLA or cross-platform byte equality follows from E8/E9.

The consumer imports `geolint_core`, supplies immutable bytes, explicit finite
Resource Budget and Execution Control, and handles complete Validation Results
or typed failures. Installation with `uv sync --locked` supplies the editable
project and installed CLI verified by the corpus. The future worker can reuse
C without depending on private modules or shell execution. Integration into
the sibling `geolint-web` repository has not been performed by this audit.

The independent versions are Validation Contract schema v1, Validation Result
schema v2, Findings GeoPackage artifact schema v2, CLI error schema v2,
conformance corpus v1, engine release/build/fingerprint, and immutable
`phase01-local-v1`.

## Out-of-scope boundary

Each exclusion in #18 was checked against the public API, dependency list,
command surface and artifact writers (E6). The excluded functionality remains
outside this repository's Phase 01 acceptance claim:

1. `geolint-web`, worker/UI, authentication, projects, Contract Draft and Contract
   Publication lifecycle, assignment, workflow audit/retention and SaaS control plane.
2. Formal acceptance authority for Local Validation or remote contract resolution.
3. PyPI publication, post-editable packaging, public release mechanics and long-term policy.
4. Public plugins/registries, third-party Rules, Rule filtering or Verdict thresholds.
5. Repair, normalization, reprojection or other changes to submitted data.
6. Out-of-core, streaming, distributed or parallel validation; larger budgets do not add these.
7. Hard process, resource or native containment inside the library; the supervisor owns it.
8. Additional diagnostic/archive/web/QGIS artifact formats or output-plugin registries.
9. Percentage progress; no public progress interface exists.
10. Project-specific/telecommunications reference acceptance data.
11. Canonical Web map projection or browser consumption of `findings.gpkg`.
12. Performance SLAs or byte equality outside the declared compatibility boundary.

## Discrepancies and release gate

No discrepancy below is implicitly waived. The original findings remain in
the ledger, with their resolutions and maintenance obligations. E8/E9 supply
passing PR, portability and full scheduled-class evidence on one selected SHA.
There are no unresolved implementation or execution-gate discrepancies in
this audit's editable-consumer scope.

| ID | Finding | Requirement | Required follow-up |
| --- | --- | --- | --- |
| D1 | Resolved by issue #48 (E8): every PR and `main` push runs `linux-certified-quality`, required alongside both portability checks, including for administrators. | #18 T12, story 45 | Preserve the stable required checks and obtain passing evidence on each selected candidate. |
| D2 | Resolved by issue #48 (E8): PR and scheduled/RC Linux quality jobs block on the reviewed complete manifest and both corpus fingerprints, and require exact goldens. Deliberate manifest/fingerprint drift fails with retained diagnostics. | #18 Linux golden release gate and determinism compatibility boundary | Use reviewed recertification for intentional engine/native changes; portability remains semantic and timing/drift reports informational. |
| D3 | Resolved by E9: the complete scheduled-class workflow on the selected candidate passed blocking Linux certification, all 412 compact tests and all fourteen full ceilings. E8 supplies the required PR/portability checks on that same SHA. | #42 successful workflow execution; #18 release-candidate evidence | Repeat the full workflow before promoting a later candidate. This evidence is manual dispatch; no historical cron/RC-tag execution or public release is claimed. |
| D4 | Resolved by issue #49's bounded probes (E7): overlapping calls, independent cancellation and cleanup, required Linux locales/hash seeds, changed paths/creation/filesystem/layer-discovery order, native nearest-match permutations and logical artifacts. | #18 stories 40–41 and determinism decision | Maintain the probes in the compact gate and provision locales. E7 does not claim exhaustive proof or resolve the other release discrepancies. |
| D5 | Resolved by #47: differential comparison isolated ambient zlib versus zlib-ng deflate streams; the pinned zlib-ng producer reproduces all reviewed ZIP variants without input/golden changes. Generator reproduction and negative compression-drift probes pass in E8/E9. | #18 reviewed deterministic generators and green compact quality gate | Preserve the separate producer recipe and fail reproduction on drift; see the [diagnosis and regression evidence](phase01-package-producer.md). |

For release acceptance require the locked Linux quality gate, certified JSON
goldens, complete compact core/CLI corpus, all full-ceiling jobs, and both
required portability jobs to be green for the selected candidate. Preserve
the observed native manifest, logical ceiling reports, JUnit and artifact
evidence. Wall-clock and RSS remain informational. An engine/native change
requires explicit compatibility review, never automatic golden regeneration.

README native versions were corrected to the observed certified stack, and
ADR 0001 now distinguishes the historical exit-2 behavior from the completed
exit-4 contract. The domain vocabulary follows `CONTEXT.md`: FAIL is a
completed Verdict; Contract Validation Failure and Technical Failure produce
no Validation Result. Artifact failure follows completion and cannot change
that Verdict.
