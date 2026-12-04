# Reading map: Geodit

**Mapped at:** `2a8e6ed` (2026-11-30) · **Scope:** whole repo

## If you have one hour

1. [Slice 1: `geodit validate` from the command line](#slice-1-geodit-validate-from-the-command-line): the whole run end to end, the five public core calls, exit codes and the order errors win in.
2. [Slice 4: One Validation Run](#slice-4-one-validation-run-evaluating-the-rule-plan): the heart of the engine. Execution order, how one Rule's Finding withholds another Rule, Finding IDs, and why every source edit changes the goldens.
3. [Slice 5: A Rule Type, from declaration to Findings](#slice-5-a-rule-type-from-declaration-to-findings): where most feature work lands, and the checklist for adding a Rule Type.

## The system in brief

Geodit checks a spatial Dataset Artifact (a GeoPackage or a ZIP of Shapefiles) against a
YAML Validation Contract and returns a Validation Result with a PASS/FAIL Verdict, or a
Technical Failure / Contract Validation Failure when it cannot. It is a Python 3.14 library,
`src/geodit_core`, wrapped by a thin Click CLI, `src/geodit_cli` (ADR 0001, ADR 0003: engine
and CLI only, no service). Reading goes through pyogrio/GDAL, geometry through Shapely/GEOS, CRS
through pyproj/PROJ. Nothing runs as a long-lived process: the only executable is the `geodit`
console script (`pyproject.toml` `[project.scripts]`). The core is
`geodit_core/__init__.py` (the public API), `_validation.py` (one Validation Run),
`_dataset_artifact/` (format adapters), `_validation_contract/` (contract loading and the Rule
plan) and `_rule_types/` (the 11 built-in Rule Types, ADR 0007). CI (`.github/workflows/`)
runs the certified Linux suite, macOS/Windows smoke tests, a weekly stress/calibration run and the
MkDocs build. The test tree holds byte-exact goldens (`tests/corpus/json_v1`,
`tests/conformance/v1`) that pin canonical JSON and the Findings GeoPackage.

**Hotspots** (most changed files still present; lockfiles, deleted modules and generated goldens
excluded): `src/geodit_core/_validation.py` (37 commits), `src/geodit_core/__init__.py` (30),
`src/geodit_cli/main.py` (19), `src/geodit_core/_rule_types/unique_values.py` (12),
`src/geodit_core/_dataset_artifact/_ogr.py` (12), `src/geodit_core/_rule_types/_run.py` (10),
`src/geodit_core/_rule_types/endpoint_near_feature.py` (10), `src/geodit_core/_provenance.py` (10),
`src/geodit_core/_findings.py` (10), `src/geodit_core/_dataset.py` (10),
`src/geodit_core/_dataset_artifact/geopackage.py` (10). The most changed files overall are the
golden JSON files under `tests/conformance/v1/` and `tests/corpus/json_v1/` (37–41 commits each),
regenerated on every engine build change.

`docs/onboarding-research.md` (Polish) gives a different, complementary order: every module after
everything it imports. Use it as a dependency index; this map is the execution-path view.

## Entry points

| Type | Entry point | Registered at | Slice |
|---|---|---|---|
| CLI | `geodit validate` / `geodit v` | `src/geodit_cli/main.py:135`, `:136`; console script `pyproject.toml:31` | 1 |
| CLI | `geodit --version` | `src/geodit_cli/main.py:27` | 1 |
| CLI | `python -m geodit_cli.main` | `src/geodit_cli/main.py:142` | not traced: same as 1 |
| Library API | `load_validation_contract` | `src/geodit_core/__init__.py:48` (exported in `__all__`, `:161`) | 2 |
| Library API | `validate_dataset_artifact` | `src/geodit_core/__init__.py:66` | 3, 4 |
| Library API | `plan_publication`, `publish_validation_result`, `serialize_validation_result_json` | `src/geodit_core/__init__.py:131`, `:150`, `:123` | 6 |
| Library API | `ExecutionProfile.default()` | `src/geodit_core/_execution_profile.py:125` | 1 (step 7) |
| Plugin registry | Rule Types, keyed by the contract's `type:` string | `REGISTRY`, `src/geodit_core/_rule_types/__init__.py:25` | 5 |
| Plugin registry | Dataset Artifact adapters, first `recognizes` match wins | `ADAPTERS`, `src/geodit_core/_dataset_artifact/__init__.py:24` | 3 |
| Signal hook | SIGINT → cancellation token during `validate` | `src/geodit_cli/_interrupts.py:27` | 1 |
| Scheduled | Stress and calibration, Mondays 03:23 UTC (also `v*-rc*` tags, manual) | `.github/workflows/stress-calibration.yaml:5` | 7 (`full-ceilings`), 8 (`public-behavior`) |
| CI | Linux certified quality (PRs, pushes to `main`) | `.github/workflows/linux-quality.yaml:3` | 8 |
| CI | Portability smoke (macOS, Windows) | `.github/workflows/portability-smoke.yaml:3` | not traced: runs tests from 1 and 9 |
| CI | User documentation build and deploy | `.github/workflows/docs.yaml:3` | not traced: MkDocs only |
| CI | Claude review, `@claude`, Dependabot review | `.github/workflows/claude-code-review.yaml:2`, `claude.yaml:2`, `claude-dependabot-review.yaml:2` | not traced: external action |
| Script | `tests/stress_runner.py` | `tests/stress_runner.py:218` | 7 |
| Script | `tests/check_linux_certification.py` | `tests/check_linux_certification.py:149` | 8 |
| Script | Conformance generators | `tests/conformance/v1/generators/build_packages.py:223`, `build_contracts.py:81`, `setup_zip_producer.sh` | 9 |
| Script | UAT scripts | `scripts/uat/build_uat_package.py:639`, `run_uat.py:21`, `check_result.py:65` | 10 |
| Script | `scripts/ralph.sh` | | not traced: agent automation |
| Test hook | `--require-linux-certification` | `pytest_addoption`, `tests/conftest.py:14` | 8 |
| Git hooks | pre-commit (Ruff, Mypy), pre-push (pytest) | `.pre-commit-config.yaml:5` | not traced: tooling |
| HTTP / RPC | none found | searched for Flask, FastAPI, Django, gRPC, aiohttp; ADR 0003 rules out a service | |
| Queue consumers | none found | searched for Celery, Kafka, consumers, subscribers | |
| Framework hooks | none besides Click's command classes (`src/geodit_cli/_outcomes.py:160`, `:175`) | | 1 |
| Migrations, fixtures | none: no database | | |
| UI | none | | |

## Domain data

Terms (Dataset Artifact, Rule, Rule Type, Finding, Verdict, Technical Failure…) are defined in
[`CONTEXT.md`](../CONTEXT.md). There is no database and no migrations: every entity below is an
immutable in-memory dataclass. Coordinates are in the contract's `expected_crs`; the only time
unit is seconds (`ExecutionControl.max_elapsed_seconds`).

| Entity | Defined at | Key fields | Relations |
|---|---|---|---|
| `ValidationContract` (public) | `src/geodit_core/_validation_contract/__init__.py:16` | `content_sha256` (identity of the loaded bytes), `contract_id`, `contract_version`, `expected_crs`; `eq=False` (identity equality) | wraps one `_ValidationContract` and its `_RulePlan` |
| `_ValidationContract` | `src/geodit_core/_validation_contract/_schema.py:266` | `schema_version`, `contract_id`, `contract_version`, `expected_crs`, `boundary` (nullable) | 0–1 `_Boundary`, 1–N `_DeclaredRule` in declaration order |
| `_DeclaredRule` / `_RuleHeader` | `src/geodit_core/_rule_types/_rule_type.py:160` / `:52` | `rule_id` (unique per contract), `severity`, `suggested_action`, `configuration` (a per-type dataclass) | N–1 `_RuleType` |
| `_RuleType` | `src/geodit_core/_rule_types/_rule_type.py:59` | `name` (the contract's `type:` key), `configuration` type, `evaluate` callable, `fact_kinds`, `needs` | sealed `REGISTRY` of 11 at `src/geodit_core/_rule_types/__init__.py:25` |
| `_Boundary` | `src/geodit_core/_validation_contract/_boundary.py:15` | `bbox`, `wkt_geometry` (nullable), `geometry` (lazy `cached_property`, imports Shapely on first use) | |
| `_RulePlan` / `_PlannedRule` | `src/geodit_core/_validation_contract/_plan.py:54` / `:33` | `declaration_order` vs `execution_order`; `requires`, `optional_requires`, `produces` | 1–N `_Fact` per rule |
| `_Fact` / `_FactKind` | `src/geodit_core/_facts.py:27` / `:16` | `kind` (7 kinds: layer/field/CRS presence, CRS match, geometry usable/valid, coordinate range), `selectors` (layer first) | links a provider Rule to the Rules that need its data |
| `_Dataset` | `src/geodit_core/_dataset.py:145` | `format` (`geopackage`, `shapefile_zip`), `content_sha256` | 1–N `_Layer` |
| `_Layer` | `src/geodit_core/_dataset.py:129` | `name`, `feature_count` | `Mapping[str, _Field]`, 0–1 `_GeometryColumn` |
| `_Field` | `src/geodit_core/_dataset.py:70` | `logical_type` (nullable `_LogicalType`, `:26`), `source_type` (`SourceType`, format vocabulary), `nulls` (NumPy bool array), `values` (nullable NumPy array) | |
| `_GeometryColumn` / `_GeometryState` | `src/geodit_core/_dataset.py:110` / `:100` | `crs` (nullable), `crs_status` (`_CrsStatus`: missing/unusable/usable, `:20`), `geometries` (NumPy array of Shapely objects) | 1 `_GeometryState` per feature |
| `ResourceBudget` / `ExecutionControl` / `ExecutionProfile` | `src/geodit_core/_execution_profile.py:25` / `:89` / `:118` | 14 `max_*` limits; `max_elapsed_seconds`, `cancellation_token` (nullable) | `ExecutionProfile` = budget + control; `default()` at `:125` |
| `ValidationResult` | `src/geodit_core/_validation_result.py:144` | `verdict`; `__post_init__` (`:153`) raises `InvalidValidationRequestError` if it contradicts itself | 1 `ResultProvenance`, 1 `RuleOutcome` per declared Rule, 0–N `Finding`, 1 `ResultSummary` |
| `Finding` | `src/geodit_core/_validation_result.py:82` | `finding_id`, `rule_id`, `severity`, `target` (one of `DatasetTarget`/`LayerTarget`/`FieldTarget`/`FeatureTarget`, `:39`–`:59`), `details`, `diagnostic_geometry` (`Point` or `None`) | N–1 Rule (by `rule_id`) |
| `RuleOutcome` | `src/geodit_core/_validation_result.py:102` | `status` (`RuleOutcomeStatus`: completed/not_evaluated), `finding_count`, `root_blocking_finding_ids` | 1–1 declared Rule |
| `ResultProvenance` | `src/geodit_core/_validation_result.py:16` | `dataset_artifact_sha256`, `dataset_artifact_format`, `validation_contract_sha256`, `engine_build_sha256`, `compatibility_fingerprint` | |
| `Severity` / `Verdict` | `src/geodit_core/_severity.py:6` / `src/geodit_core/_verdict.py:6` | `Severity.is_blocking`: `error`, `critical` block | |
| `TechnicalFailure` | `src/geodit_core/_technical_failure.py:58` | `code` (must be a key of `_FAILURES`, `:22`), `category` (`TechnicalFailureCategory`, `:10`), `details` | |
| `ContractValidationError` / `InvalidValidationRequestError` / `ArtifactGenerationError` | `src/geodit_core/_errors.py:44` / `:40` / `:48` | `code`, `message`, `details` (read-only `MappingProxyType`) | base `_StructuredPublicError` `:13` |
| `PublicationPlan` / `CommitState` | `src/geodit_core/_publication.py:32` / `:23` | destinations, `replace`, `inputs`; `json_committed`, `findings_committed`, `verdict` | |

## Reading order

| # | Slice | Read after | Status |
|---|---|---|---|
| 1 | `geodit validate` from the command line | | |
| 2 | Loading a Validation Contract | 1 | |
| 3 | Reading a Dataset Artifact | 1 | |
| 4 | One Validation Run: evaluating the Rule plan | 2 (it builds the Rule plan and facts this slice consumes) | |
| 5 | A Rule Type, from declaration to Findings | 4 (block vs mask, the `_RuleRun` API) | |
| 6 | Publishing canonical JSON and the Findings GeoPackage | 4 (the `ValidationResult` it projects) | |
| 7 | Scheduled stress and calibration run | 3 (where each budget is charged) | |
| 8 | Linux certification check and engine-build recertification | 4 (the engine build hash), 6 | |
| 9 | Regenerating the conformance corpus fixtures | 8 | |
| 10 | Manual UAT scripts | 1 | |

## Slices

### Slice 1: `geodit validate` from the command line

**Trigger:** `geodit validate DATASET_ARTIFACT -c contract.yml [--json PATH] [--findings PATH] …`
**Covers:** the alias `geodit v`, `geodit --version` (`click.version_option`, `src/geodit_cli/main.py:27`), stdin input (`DATASET_ARTIFACT` = `-`)

**Path**
1. `pyproject.toml:31` → console script `geodit = "geodit_cli.main:cli"` → `cli = click_cli` (`src/geodit_cli/main.py:139`)
2. `src/geodit_cli/main.py:26` → `click_cli` group with `cls=UsageErrorGroup`; `validate` registered twice at `:135` and `:136` (`v`)
3. `src/geodit_cli/_outcomes.py:160` → `UsageErrorCommand.make_context` / `:175` `UsageErrorGroup.resolve_command`: a Click `UsageError` gets exit code 64 and Click prints it
4. `src/geodit_cli/main.py:91` → `click_validate`
5. `src/geodit_cli/main.py:108` → `cancellation_on_interrupt()` (`src/geodit_cli/_interrupts.py:19`): replaces the SIGINT handler with `record_interrupt` (`:24`), which only sets `_InterruptToken.cancelled`
6. `src/geodit_cli/main.py:108` → `reported_failures(error_format)` (`src/geodit_cli/_outcomes.py:149`): any `Exception` → `classify_failure` (`:79`, exception type → `Diagnostic` + `ExitCode`, `:23`) → `emit_error` (`src/geodit_cli/_presentation.py:66`) → `exit_with` (`src/geodit_cli/_outcomes.py:55`)
7. `src/geodit_cli/main.py:109` → `effective_execution_profile` (`src/geodit_cli/_execution_profile.py:91`): `ExecutionProfile.default()` or `_profile_values` (`:49`, strict JSON, ≤ 1 MiB, duplicate keys rejected), `--limit` overrides (`:104`), `ExecutionControl` (`:124`), `ResourceBudget` (`:130`). Errors → `ExecutionProfileError` → exit 64
8. `src/geodit_cli/main.py:110` → `geodit_core.plan_publication` (`src/geodit_core/__init__.py:131`) with `local_input_files` (`src/geodit_cli/_inputs.py:23`) → [Slice 6](#slice-6-publishing-canonical-json-and-the-findings-geopackage). Unsafe destination → exit 5 before any input is read
9. `src/geodit_cli/main.py:117` → `show_start` (`src/geodit_cli/_presentation.py:104`), only with `--error-format text`
10. `src/geodit_cli/main.py:118` → `capture_contract` (`src/geodit_cli/_inputs.py:36`) → `geodit_core.load_validation_contract` (`:43`) → [Slice 2](#slice-2-loading-a-validation-contract). Unreadable/empty file → `ContractAccessFailure` → exit 3
11. `src/geodit_cli/main.py:119` → `capture_dataset_artifact` (`src/geodit_cli/_inputs.py:46`): reads at most `max_source_bytes + 1` bytes (`:49`) from the path or stdin
12. `src/geodit_cli/main.py:122` → `geodit_core.validate_dataset_artifact` (`src/geodit_core/__init__.py:66`) with the interrupt token put into `ExecutionControl` → [Slice 3](#slice-3-reading-a-dataset-artifact) (`:106`) and [Slice 4](#slice-4-one-validation-run-evaluating-the-rule-plan) (`:107`)
13. `src/geodit_cli/main.py:130` → `geodit_core.publish_validation_result` (`src/geodit_core/__init__.py:150`) → Slice 6
14. `src/geodit_cli/main.py:131` → `show_result` (`src/geodit_cli/_presentation.py:123`): bounded stderr report, at most 10 Findings (`_PREVIEW_LIMIT`, `:26`), blocking ones only on FAIL
15. `src/geodit_cli/main.py:132` → `exit_with(verdict_exit_code(result.verdict))` (`src/geodit_cli/_outcomes.py:51`) → effect: `click.exceptions.Exit(0 | 1)`

**Data:** `ExecutionProfile`, `PublicationPlan`, `ValidationContract`, Dataset Artifact bytes, `ValidationResult`; CLI-only `Diagnostic` (`src/geodit_cli/_outcomes.py:35`)
**Side effects:** SIGINT handler swapped for the command's duration; reads the contract, the Dataset Artifact (file or stdin) and the optional profile; canonical JSON to stdout or a file; optional GeoPackage; status and diagnostics on stderr; the exit code (0, 1, 2, 3, 4, 5, 64, 130)
**Tests:** `tests/test_cli_validation.py::test_validate_emits_canonical_json_for_pass` (read first); `tests/test_cli_outcomes.py` (one test per exit code); `tests/test_cli_execution_profile.py::test_output_preflight_precedes_contract_content_failure` and `::test_contract_content_failure_precedes_dataset_artifact_read` (step order); `tests/test_cli_presentation.py`; `tests/test_click_adapter.py`; `tests/test_console_script.py` (installed script)
**Breakpoints**
- `src/geodit_cli/main.py:118`: the effective profile and publication plan are settled, no input read yet
- `src/geodit_cli/main.py:122`: the exact bytes and budget the core receives
- `src/geodit_cli/_outcomes.py:155`: the exception behind any exit other than 0/1

**Traps**
- The step order sets which error wins: profile (64), then destinations (5), then contract (3), then Dataset Artifact access (2). Tests pin it.
- The CLI calls `geodit_core.<function>` through the module (`src/geodit_cli/main.py:8`, `src/geodit_cli/_inputs.py:8`) so tests can `monkeypatch.setattr(geodit_core, …)` (`tests/test_cli_validation.py:180`). A `from geodit_core import validate_dataset_artifact` would silently bypass those tests.
- Ctrl+C never raises `KeyboardInterrupt` here; it flips the token. The core observes it at its next meter charge (`src/geodit_core/_metering.py:54`). An interrupt during publication or the report is ignored and the run exits with its Verdict.
- The deadline clock starts in `_Meter.__init__` (`src/geodit_core/_metering.py:36`), inside `validate_dataset_artifact`: contract loading and stdin capture are not timed.
- PASS and FAIL leave through an exception (`click.exceptions.Exit`), which `reported_failures` lets through (`src/geodit_cli/_outcomes.py:152`).
- Usage errors are printed by Click as plain text even with `--error-format json` (`tests/test_cli_presentation.py::test_parser_errors_remain_text_even_when_json_was_requested`).
- `--status auto` tests `isatty()` on stderr; under `CliRunner` nothing prints unless `--status always`.
- An `ArtifactGenerationError` without `commit_state` came from planning; with one, its details carry the completed `verdict` and the text message ends with "Completed Verdict: …" (`src/geodit_cli/_presentation.py:96`).

### Slice 2: Loading a Validation Contract

**Trigger:** `geodit_core.load_validation_contract(validation_contract_bytes)`, from the CLI at `src/geodit_cli/_inputs.py:43` or any Python caller
**Covers:** both outcomes, `ValidationContract` and `ContractValidationError`

**Path**
1. `src/geodit_core/__init__.py:51` → `_validate_request_bytes` (`:114`): non-empty `bytes`, else `InvalidValidationRequestError`
2. `src/geodit_core/__init__.py:57` → lazy import of `_loading`, which on first call imports `_rule_types`: `REGISTRY` (`src/geodit_core/_rule_types/__init__.py:25`), each `_RuleType.__post_init__` (`src/geodit_core/_rule_types/_rule_type.py:71`) reading its configuration's `Annotated` specs via `configuration_specifications` (`src/geodit_core/_validation_contract/_specification.py:169`), then `RULE_SCHEMA` / `CONTRACT_SCHEMA` (`src/geodit_core/_validation_contract/_schema.py:37`, `:92`)
3. `src/geodit_core/_validation_contract/_loading.py:14` → `check_validation_contract`
4. `src/geodit_core/_validation_contract/_loading.py:21` → `read_untrusted_yaml` (`src/geodit_core/_untrusted_yaml.py:106`): size (`:107`, 1 MiB), UTF-8 (`:119`), `_read_stream` (`:196`, `yaml.parse` events into a flat node table; aliases reported at `:212`), `_inspect` (`:303`: node/depth/scalar limits `:25`–`:28`, allowed tags, `_inspect_mapping` `:353` for duplicate and merge keys), `_construct` (`:410`) to plain dicts. Returns `_YamlDocument` or `_YamlRejection`; never raises on bad YAML
5. `src/geodit_core/_validation_contract/_loading.py:22` → structural diagnostics with paths rewritten by `display_path` (`src/geodit_core/_validation_contract/_schema.py:220`); `:28` a `_YamlRejection` stops here
6. `src/geodit_core/_validation_contract/_loading.py:30` → `read_contract` (`src/geodit_core/_validation_contract/_schema.py:275`) → `_SchemaWalk.mapping` (`:297`) → `_value` (`:319`); Rule configurations by `REGISTRY[type]` (`:360`); duplicate `rule_id` (`:373`); boundary via `parse_boundary` (`src/geodit_core/_validation_contract/_boundary.py:30`, bbox `:49` or WKT `:68`); `_build_contract` (`src/geodit_core/_validation_contract/_schema.py:418`)
7. `src/geodit_core/_validation_contract/_loading.py:31` → `_unmet_needs` (`:39`) on the raw document → `_ContractNeed.unmet_by` (`src/geodit_core/_validation_contract/_needs.py:28`): missing boundary, non-metric CRS for `endpoint_near_feature` (pyproj imported at `:44`)
8. `src/geodit_core/_validation_contract/_loading.py:32` → any diagnostic → `_raise_contract_error` (`src/geodit_core/_contract_validation_failure.py:39`) → effect: `ContractValidationError("contract_validation_failed")` with sorted `{code, path, message}` diagnostics
9. `src/geodit_core/_validation_contract/_loading.py:35` → `compile_rule_plan` (`src/geodit_core/_validation_contract/_plan.py:59`): `_plan_rule` (`:159`) → `_RuleType.facts` (`src/geodit_core/_rule_types/_rule_type.py:116`); `_FactProviders` (`src/geodit_core/_facts.py:98`); `_validate_plan` (`src/geodit_core/_validation_contract/_plan.py:97`) → plan diagnostics raised at `:70`; topological `execution_order` (cycle → `AssertionError`, `:90`)
10. `src/geodit_core/_validation_contract/_loading.py:35` → effect: `ValidationContract(contract, plan, "sha256:" + sha256(source))`
11. `src/geodit_core/__init__.py:60` → `ContractValidationError` re-raised; any other exception → `unexpected_failure` (`src/geodit_core/_technical_failure.py:88`)

**Data:** the contract bytes; builds `_ValidationContract`, `_DeclaredRule`, `_Boundary`, `_RulePlan`, `_PlannedRule`, `_Fact`
**Side effects:** none besides lazy imports (PyYAML; Shapely only for a WKT boundary; pyproj only for the metric-CRS need)
**Tests:** `tests/test_public_contract_loading.py::test_contract_diagnostics_are_reported_with_their_code_path_and_message` (read first), `::test_planning_diagnostics_are_contract_validation_failures`, `::test_engine_fault_while_loading_is_a_technical_failure`, `::test_valid_contract_exposes_its_content_identity_and_contract_details`; `tests/test_validation_contract_loading.py::test_forbidden_yaml_features_are_rejected`; `tests/test_contract_yaml_gate.py`; `tests/test_rule_dependency_planning.py`
**Breakpoints**
- `src/geodit_core/_validation_contract/_loading.py:30`: `document` (accepted or rejected), its structural diagnostics and plain data
- `src/geodit_core/_validation_contract/_loading.py:32`: structural, schema and need diagnostics merged; this line picks the outcome
- `src/geodit_core/_validation_contract/_plan.py:68`: each rule's `requires` / `produces` facts and the plan diagnostics

**Traps**
- Three diagnostic tiers: a `_YamlRejection` stops everything; structural, schema and need diagnostics are reported together; plan diagnostics appear only when those are empty.
- `_unmet_needs` reads the raw `type` string, so `missing_boundary` is reported even when the Rule is otherwise invalid.
- The SHA-256 covers the raw input bytes, after the plan compiles: two byte-different files declaring the same contract get different identities.
- Diagnostic paths never contain user keys (they appear as `<field>`), and messages never repeat user text (`tests/test_display_safe_contract_diagnostics.py`).
- `REGISTRY` and the schemas are built on the first call, not on `import geodit_core`: a broken Rule Type declaration shows up as a Technical Failure from `load_validation_contract`.
- No code under `_validation_contract/` may name a Rule Type string (`tests/test_contract_schema.py:34`); the loader stays generic.

### Slice 3: Reading a Dataset Artifact

**Trigger:** `read_metered_dataset_artifact(dataset_artifact_bytes, meter)` (`src/geodit_core/_dataset_artifact/__init__.py:39`), called at `src/geodit_core/__init__.py:106`
**Covers:** the GeoPackage adapter (traced in full) and the Shapefile ZIP adapter (where it differs); `read_dataset_artifact` (`src/geodit_core/_dataset_artifact/__init__.py:27`), the same path with a default meter, used by tests

**Path**
1. `src/geodit_core/__init__.py:105` → `_Meter(resource_budget, execution_control)` (`src/geodit_core/_metering.py:31`), shared with Slice 4
2. `src/geodit_core/_dataset_artifact/__init__.py:47` → `meter.charge_source_bytes` (`src/geodit_core/_metering.py:57`)
3. `src/geodit_core/_dataset_artifact/__init__.py:48` → first adapter in `ADAPTERS` (`:24`) whose `recognizes` matches: GeoPackage (`src/geodit_core/_dataset_artifact/geopackage.py:45`, SQLite header + application id) or ZIP (`src/geodit_core/_dataset_artifact/shapefile_zip.py:83`, `PK` signatures); none → `TechnicalFailure("unsupported_dataset_artifact_format")` (`src/geodit_core/_dataset_artifact/__init__.py:50`)
4. `src/geodit_core/_dataset_artifact/__init__.py:52` → `adapter.open(source, meter)`. GeoPackage: `src/geodit_core/_dataset_artifact/geopackage.py:55` writes the bytes to `dataset-artifact.gpkg` (`:59`) in `temporary_directory` (`src/geodit_core/_dataset_artifact/_ogr.py:40`) and yields `_OpenedGeoPackage` (`src/geodit_core/_dataset_artifact/geopackage.py:65`)
5. `src/geodit_core/_dataset_artifact/__init__.py:53` → `_read_layers` (`:63`): `layer_names` (`src/geodit_core/_dataset_artifact/geopackage.py:72`, `pyogrio.list_layers`), `charge_layer_count`, then for every layer `declared_counts` (`:77`, `pyogrio.read_info`) and `meter.charge_layer` (`src/geodit_core/_dataset_artifact/__init__.py:75`) before any layer is read
6. `src/geodit_core/_dataset_artifact/__init__.py:83` → `_read_layer`: `read_columns` (`src/geodit_core/_dataset_artifact/geopackage.py:84`) → `LatestOgrLayerRead` (`src/geodit_core/_dataset_artifact/_ogr.py:78`) → `read_ogr_layer` (`:95`, one `pyogrio.raw.read`); more data than declared → reading error (`src/geodit_core/_dataset_artifact/__init__.py:94`); each column → `canonical_field` (`src/geodit_core/_dataset_artifact/_canonical.py:37`, variable-width values charged one by one at `:134`; unconvertible values become `_UnreadableValue`)
7. `src/geodit_core/_dataset_artifact/geopackage.py:88` → `read_geometry`: re-reads WKB from SQLite (`_geometry_wkb`, `:106`; `_extract_geopackage_geometry`, `:151`) because OGR drops the GeoPackage header, reorders by FID, checks every geometry's SRS → `decoded_geometry_column` (`src/geodit_core/_dataset_artifact/_canonical.py:188`) → `_decoded_geometry` (`:209`, Shapely `from_wkb`, coordinates charged) and `_crs_status` (`:225`) → `_Layer`
8. ZIP instead: `open` (`src/geodit_core/_dataset_artifact/shapefile_zip.py:87`) → `_validate_shapefile_archive` (`:146`) before extraction: entry and uncompressed-size budgets from declared sizes, `_validated_member_path` (`:274`: no `..`, absolute, backslash, drive or special files), allowed extensions, `.dbf` names (`:219`), `.prj` via pyproj (`:239`), `.cpg` (`:250`); layer = file stem (`:106`); first `declared_counts` (`:115`) runs `_extract_archive` (`:292`) in 1 MiB chunks; `read_geometry` (`:130`) uses OGR's WKB directly
9. `src/geodit_core/_dataset_artifact/__init__.py:54` → `_DatasetArtifactReadingError` → `unreadable_dataset_artifact` (`src/geodit_core/_technical_failure.py:77`) → `TechnicalFailure("dataset_artifact_unreadable")`
10. `src/geodit_core/_dataset_artifact/__init__.py:58` → effect: `_Dataset(format, content_sha256="sha256:…", layers)`; the temp directory is already gone

**Data:** the input bytes; writes only in a `geodit-*` temp directory; builds `_Dataset`, `_Layer`, `_Field`, `_GeometryColumn`
**Side effects:** temp directory created and removed (honours `$TMPDIR`); native reads through pyogrio/GDAL and `sqlite3`; meter counters for features, coordinates and variable-width bytes
**Tests:** `tests/test_adapter_conformance.py::test_equivalent_inputs_read_into_the_same_dataset_model` (read first), `::test_declared_counts_are_charged_before_any_data_is_materialised`; `tests/test_shapefile_zip_ingestion.py::test_public_validation_rejects_unsafe_archive_paths_atomically`; `tests/test_resource_limit_failures.py::test_the_earliest_exceeded_reading_limit_fails_the_run`; `tests/test_environmental_determinism.py::test_temporary_paths_and_native_layer_enumeration_preserve_completed_results`; `tests/test_geopackage_ingestion.py`
**Breakpoints**
- `src/geodit_core/_dataset_artifact/__init__.py:48`: which adapter recognised the bytes
- `src/geodit_core/_dataset_artifact/__init__.py:75`: declared counts against the meter, before any data is read
- `src/geodit_core/_dataset_artifact/__init__.py:54`: `error.reason` and `__cause__` (the library exception) before it becomes a Technical Failure

**Traps**
- "The engine validates exactly the bytes it hashed": the SHA-256 is taken from the same `source` after a successful read (`:58`), never for a failed one.
- `recognizes` is a signature check in `ADAPTERS` order. A broken file with a GeoPackage signature fails as unreadable; it never falls through to the ZIP adapter.
- Each adapter translates a whitelist of library exceptions into `_DatasetArtifactReadingError` (`reading_errors_translated`, `src/geodit_core/_dataset_artifact/_ogr.py:32`). Anything else becomes `engine_internal_error` at `src/geodit_core/__init__.py:111`.
- `_UnreadableValue` does not fail the read; it raises when a Rule reads the value (`src/geodit_core/_dataset.py:92`), mapped at `src/geodit_core/_validation.py:50`.
- Deadline and cancellation are checked between native calls, never inside one (`pyogrio.raw.read`, `testzip`).
- GeoPackage layer order is whatever `pyogrio.list_layers` returns; results do not depend on it (the determinism test reverses it), because Findings are sorted later (Slice 4, step 10).

### Slice 4: One Validation Run: evaluating the Rule plan

**Trigger:** `evaluate_dataset(validation_contract, dataset, meter=meter)`, called at `src/geodit_core/__init__.py:107`
**Covers:** in-memory evaluation used by tests (`tests/support/validation.py:68`, `evaluate_contract`)

**Path**
1. `src/geodit_core/_validation.py:26` → `evaluate_dataset`: takes the `_contract` and `_plan` built in Slice 2 (`:40`)
2. `src/geodit_core/_validation.py:41` → `_evaluate_rule_plan` (`:56`): `_FactSettlement` (`src/geodit_core/_facts.py:136`), `_RunState` (`src/geodit_core/_rule_types/_run.py:18`, per-run memo), `_FindingsCollector(meter)` (`src/geodit_core/_findings.py:47`)
3. `src/geodit_core/_validation.py:69` → loop over `plan.execution_order` (providers before consumers, ties by declaration index); `:70` `meter.charge_work()` (`src/geodit_core/_metering.py:44`)
4. `src/geodit_core/_validation.py:74` → `settlement.roots(prerequisites)` (`src/geodit_core/_facts.py:142`); if any, NOT_EVALUATED (`src/geodit_core/_validation.py:76`) and `withhold` (`:80` → `src/geodit_core/_facts.py:155`) passes the same roots on to this Rule's facts
5. `src/geodit_core/_validation.py:84` → `_RuleRun` (`src/geodit_core/_rule_types/_run.py:25`) with `excluded_features` (`src/geodit_core/_facts.py:149`), `meter.for_rule()` (`src/geodit_core/_metering.py:96`), only the layers the Rule names that exist (`src/geodit_core/_validation.py:91`), `expected_crs`, `boundary`
6. `src/geodit_core/_validation.py:99` → `declaration.rule_type.evaluate(run, declaration.configuration)` → [Slice 5](#slice-5-a-rule-type-from-declaration-to-findings)
7. `src/geodit_core/_validation.py:100` → `settlement.settle(produces, run.emitted)` (`src/geodit_core/_facts.py:161`): Findings on a fact's `own_target` (`:36`, `_OWN_TARGETS` `:52`) become roots; `FeatureTarget` Findings on its layer become excluded features
8. `src/geodit_core/_validation.py:101` → COMPLETED draft
9. `src/geodit_core/_validation.py:103` → `collector.collect()` (`src/geodit_core/_findings.py:55`): sorts drafts by `_order_key` (`:149`), assigns `F000001…` by position (`:57`)
10. `src/geodit_core/_validation.py:42` → `build_result_provenance` (`src/geodit_core/_provenance.py:20`) → `_engine_compatibility` (`:45`) → `_build_content_sha256` (`:82`)
11. `src/geodit_core/_validation.py:43` → `assemble_validation_result` (`src/geodit_core/_result_assembly.py:30`): outcomes in declaration order (`_finalize_outcome`, `:51`), `summarize` (`src/geodit_core/_validation_result.py:239`), FAIL iff a Finding is blocking
12. `src/geodit_core/_validation_result.py:153` → `ValidationResult.__post_init__`: `_check_rule_coverage` (`:181`), `_check_rule_outcomes` (`:214`), Verdict and summary recomputed
13. `src/geodit_core/_validation.py:46` → final `meter.charge_work()` → effect: the `ValidationResult`. Errors (`:48`–`:53`): `TechnicalFailure` re-raised, `_DatasetArtifactReadingError` → `dataset_artifact_unreadable`, anything else → `unexpected_failure`

**Data:** reads `_ValidationContract`, `_RulePlan`, `_Dataset`; builds `Finding`, `RuleOutcome`, `ResultSummary`, `ResultProvenance`, `ValidationResult`; reads the installed `geodit_core` package files for the build hash
**Side effects:** none outside memory, besides that package read and the lazy `import pyogrio` (`src/geodit_core/_provenance.py:48`)
**Tests:** `tests/test_rule_dependency_planning.py::test_missing_layer_propagates_one_root_finding_through_transitive_dependencies` (read first), `::test_feature_masks_preserve_eligible_peers_without_blocking_the_consumer`; `tests/test_execution_control.py::test_every_interruption_check_of_rule_evaluation_observes_cancellation`, `::test_deadline_precedes_simultaneous_cancellation`, `::test_cancellation_after_completion_cannot_change_result`; `tests/test_dataset_evaluation.py::test_an_in_memory_dataset_evaluates_to_the_result_of_its_geopackage`; `tests/test_validation_result_invariants.py`
**Breakpoints**
- `src/geodit_core/_validation.py:74`: `roots` per Rule in execution order; which Rules get withheld and why
- `src/geodit_core/_validation.py:100`: `run.emitted` against the Rule's `produces`
- `src/geodit_core/_result_assembly.py:36`: sorted Findings and their IDs before the invariants run

**Traps**
- Rules run in `execution_order`; outcomes are rebuilt in `declaration_order`; Finding IDs come from `_order_key`, which starts with the declaration index. Its docstring says "Certified Finding order; any change alters Finding IDs".
- Block vs mask: only a Finding on the fact's whole target (a Layer or field) makes dependents NOT_EVALUATED. A Finding on a feature only removes that feature from dependents' `eligible_features`. A NOT_EVALUATED outcome carries the root Finding IDs, not a count.
- `settle` does not look at severity: every matching Finding becomes a root. That is safe only because planning requires prerequisite providers to be blocking Rules (`non_blocking_prerequisite_provider`, Slice 2).
- Every source file under `src/geodit_core` is hashed on every run (`src/geodit_core/_provenance.py:82`) into `engine_build_sha256` and the `compatibility_fingerprint`. Editing even a comment changes every golden JSON under `tests/` (see Slice 8). This work is not metered.
- The meter can stop the run before each Rule, per eligible feature, per Finding (`max_findings`), per spatial-pair batch and once at the end. The deadline is checked before cancellation, so the deadline wins.

### Slice 5: A Rule Type, from declaration to Findings

**Trigger:** `declaration.rule_type.evaluate(run, configuration)` at `src/geodit_core/_validation.py:99`, once per Rule that is not blocked
**Covers:** all 11 Rule Types in `REGISTRY` (`src/geodit_core/_rule_types/__init__.py:25`); `required_layers` and `endpoint_near_feature` traced in depth

**Path: declaring a Rule Type**
1. `src/geodit_core/_rule_types/required_layers.py:15` → frozen configuration dataclass with `Annotated[…, _NameList(…)]` specs; `RULE_TYPE = _RuleType(…)` (`:44`) with `fact_kinds=_FactKinds(produces=(LAYER_PRESENT,))` (`:49`)
2. `src/geodit_core/_rule_types/_rule_type.py:71` → `_RuleType.__post_init__`: `specifications` and `roles` (`_LayerRole` / `_FieldRole`); presence facts are derived from roles, never declared
3. `src/geodit_core/_validation_contract/_schema.py:58` → `REGISTRY` names become the allowed `type:` values; `:421` builds `_DeclaredRule`
4. `src/geodit_core/_rule_types/_rule_type.py:116` → `facts()` from `_references` (`:139`) and `fact_kinds`; `repeated_selector` (`:103`) feeds the `repeated_rule_selector` check (`src/geodit_core/_validation_contract/_plan.py:153`)

**Path: `required_layers`**
1. `src/geodit_core/_rule_types/required_layers.py:38` → `_evaluate`: a configured layer missing from `run.layers` is missing from the Dataset
2. `src/geodit_core/_rule_types/_run.py:115` → `_RuleRun.emit(LayerTarget(layer), …)` → `_RuleFindings.emit` (`src/geodit_core/_findings.py:92`, rule id, severity and suggested action from the Rule header; default sort key `:135`)
3. `src/geodit_core/_findings.py:80` → `_FindingsCollector.add` → `meter.charge_finding()` (`src/geodit_core/_metering.py:89`) → opaque `_FindingHandle`
4. Effect: the handle lands in `run.emitted`; Slice 4 step 7 turns a `LayerTarget` Finding into a root that blocks every Rule requiring that layer

**Path: `endpoint_near_feature`**
1. `src/geodit_core/_rule_types/endpoint_near_feature.py:65` → `_evaluate`; `run.geometry(layer)` (`src/geodit_core/_rule_types/_run.py:66`) and `run.expected_crs` (`:55`) assert the declared fact/need; `metres_per_unit` from pyproj (`src/geodit_core/_rule_types/endpoint_near_feature.py:71`)
2. `src/geodit_core/_rule_types/endpoint_near_feature.py:72` → `run.eligible_features(target_layer)` (`src/geodit_core/_rule_types/_run.py:107`): skips excluded features, charges each
3. `src/geodit_core/_rule_types/endpoint_near_feature.py:73` → `run.memoised(…)` (`src/geodit_core/_rule_types/_run.py:137`) → `_target_tree` (`src/geodit_core/_rule_types/endpoint_near_feature.py:112`, Shapely `STRtree`)
4. `src/geodit_core/_rule_types/endpoint_near_feature.py:83` → batch size from `run.spatial_candidate_pair_allowance` (`src/geodit_core/_rule_types/_run.py:88` → `src/geodit_core/_metering.py:99`)
5. `src/geodit_core/_rule_types/endpoint_near_feature.py:86` → per line feature, `_outer_line_endpoints` (`:133`); a non-linear or closed line gets a `FeatureTarget` Finding right away
6. `src/geodit_core/_rule_types/endpoint_near_feature.py:154` → `_evaluate_batch`: `STRtree.query_nearest(all_matches=True)`, then `run.charge_spatial_candidate_pairs` (`:179` → `src/geodit_core/_rule_types/_run.py:93` → `src/geodit_core/_metering.py:105`) for the whole batch
7. `src/geodit_core/_rule_types/endpoint_near_feature.py:186` → per endpoint: distance in metres; over `max_distance_m` → `run.emit(FeatureTarget(…), …, endpoint)` with the endpoint as diagnostic point. Needs `EXPECTED_CRS` and `PROJECTED_METRIC_CRS` (`:222`); produces no facts

**The other nine** (`_evaluate` / `RULE_TYPE`, all in `src/geodit_core/_rule_types/`)
- `required_columns.py:49` / `:61`: produces FIELD_PRESENT; `FieldTarget` Findings
- `field_types.py:58` / `:83`: compares `logical_type`; details carry `actual_source_type`
- `unique_values.py:82` / `:241`: two passes over `eligible_features`, custom `sort_key`, pyproj-transformed diagnostic point
- `crs_present.py:27` / `:56`: produces CRS_PRESENT; `LayerTarget` Finding when missing or unusable
- `crs_matches.py:32` / `:70`: requires CRS_PRESENT, produces CRS_MATCHES; `CRS.equals(ignore_axis_order=True)`
- `geometry_not_empty.py:29` / `:56`: produces GEOMETRY_USABLE; no geometry column blocks, null/empty features only mask
- `geometry_valid.py:27` / `:47`: produces GEOMETRY_VALID from the precomputed `_GeometryState.is_valid` (no Shapely call here)
- `coordinate_range.py:31` / `:59`: needs BOUNDARY; produces COORDINATE_IN_RANGE against the boundary bbox
- `within_boundary.py:32` / `:65`: needs BOUNDARY; Shapely `covers` on the lazy `_Boundary.geometry`

**Data:** reads `_Layer`, `_Field`, `_GeometryColumn`, `expected_crs`, `_Boundary`; writes `_Draft`s into the collector and the shared `_RunState.memo`
**Side effects:** none outside the process; Shapely and pyproj are imported lazily inside functions
**Tests:** `tests/test_required_layers_validation.py::test_missing_required_layers_produce_a_complete_deterministic_result` (read first); `tests/test_endpoint_near_feature.py::test_candidate_pair_limits_accept_equality_and_fail_atomically`, `::test_exact_nearest_tie_uses_smallest_target_feature_index`; `tests/test_rule_run.py` (a Rule cannot read a fact or need it did not declare); `tests/test_rule_type_registry.py`; one `tests/test_<type>_validation.py` per type
**Breakpoints**
- `src/geodit_core/_validation.py:99`: `run` (prerequisites, excluded features, layers) right before a Rule Type runs
- `src/geodit_core/_rule_types/endpoint_near_feature.py:179`: candidate pairs being charged
- `src/geodit_core/_facts.py:161`: emitted targets against `fact.own_target` (block vs mask)

**Traps**
- The Finding's target is part of the dependency graph: moving a Finding from `LayerTarget` to `FeatureTarget` changes which Rules run, not only the output.
- `run.layers` holds only layers present in the Dataset, so `required_layers` detects absence by membership.
- `geometry`, `crs`, `expected_crs` and `boundary` raise `AssertionError` unless the Rule Type declared the fact or need (surfaces as `engine_internal_error`).
- `memoised` keys are namespaced by Rule Type name and shared by every Rule of that type in the run: the key must include everything the value depends on.
- Optional prerequisites bind only when exactly one blocking provider exists (`src/geodit_core/_facts.py:116`); otherwise they are dropped silently.

**Adding a Rule Type** touches: a new module in `src/geodit_core/_rule_types/`, the `REGISTRY` tuple (`src/geodit_core/_rule_types/__init__.py:25`), `tests/test_rule_type_registry.py` (`_HISTORICAL_RULE_TYPES`, `:23`), `user-docs/rule-types/<name>.md` and `user-docs/examples/rule-types/<name>.yml` (enforced by `tests/test_user_docs_examples.py:146`), the count in `user-docs/rule-types/index.md:6` and the nav in `mkdocs.yml:62`–`:73`.

### Slice 6: Publishing canonical JSON and the Findings GeoPackage

**Trigger:** `geodit_core.plan_publication(…)` (`src/geodit_core/__init__.py:131`) before inputs are read, then `geodit_core.publish_validation_result(plan, result)` (`:150`); CLI call sites `src/geodit_cli/main.py:110` and `:130`
**Covers:** `serialize_validation_result_json` (`src/geodit_core/__init__.py:123`), which returns the same bytes without writing

**Path**
1. `src/geodit_core/_publication.py:77` → `plan_publication`: types checked (`_invalid_request`, `:245`), `PublicationPlan` built (`:102`)
2. `src/geodit_core/_publication.py:60` → `_check_destination` for each file destination (`_file_destinations`, `:52`; a stream is never checked): parent is a directory; an existing destination must be a regular file and needs `replace`; no input may alias it (`_same_target`, `:232`); failure → `invalid_artifact_destination` (`_unsafe`, `:241`)
3. `src/geodit_core/_publication.py:104` → destinations compared with each other
4. `src/geodit_core/_publication.py:117` → `publish_validation_result`: `CommitState(verdict, False, False)` (`:127`)
5. `src/geodit_core/_publication.py:128` → `_committing(_JSON, …)` (`:175`): wraps any failure as `ArtifactGenerationError` carrying the `CommitState` (fallback codes at `:188`)
6. `src/geodit_core/_result_schema.py:83` → `_ResultProjection.__init__`: builds the document (`_finding_document` `:166`, `_details_document` `:210`) → `canonical_json_bytes` (`:101` → `src/geodit_core/_canonical_json.py:9`: sorted UTF-8 keys, no whitespace, RFC 8785 numbers, NaN/inf rejected)
7. File: `src/geodit_core/_publication.py:134` → `_publish_file` (`:194`): `NamedTemporaryFile` beside the destination, stage, reopen `r+b` and `fsync` (`:211`–`:213`), `_verify_bytes` (`:227`), `_check_destination` again (`:215`), then `os.replace` (`:217`) with `replace`, else `os.link`; the stage file is always unlinked (`:221`). Stream: `:143` `write` + `flush`, nothing else
8. `src/geodit_core/_publication.py:145` → `json_committed=True`; no findings destination (`:148`) → return
9. `src/geodit_core/_publication.py:150` → `_committing(_FINDINGS, …)`; lazy import (`:152`); `projection.findings_geopackage_rows()` (`src/geodit_core/_result_schema.py:109`, result hash = SHA-256 of the canonical JSON just published; rows from `_finding_row`, `:234`)
10. Same `_publish_file` pipeline with `write_findings_geopackage` (`src/geodit_core/_findings_geopackage.py:37`): CRS must be `EPSG:<n>` (`:42`–`:47`); stdlib `sqlite3` (`:55`), GeoPackage pragmas (`:56`–`:57`), schema from `_GEOPACKAGE_TABLES + FINDINGS_TABLES` (`:59`, `src/geodit_core/_result_schema.py:32`), `_register_tables` (`src/geodit_core/_findings_geopackage.py:79`, fixed `last_change` `:91`), `_insert_finding` (`:103`); verified by `verify_findings_geopackage` (`:69`: integrity check, foreign keys, row count)
11. `src/geodit_core/_publication.py:166` → effect: `CommitState(verdict, json_committed=True, findings_committed=True)`, or `ArtifactGenerationError` (`src/geodit_core/_errors.py:48`) with `artifact_kind`, `commit_state` and those facts in `details`

**Data:** `ValidationResult` in; canonical JSON (file or stream) and a GeoPackage (`validation_result`, `findings` and `gpkg_*` tables) out
**Side effects:** temp files `.<name>.*.tmp` / `.gpkg` in the destination directory; `fsync` of the file (not of the directory); hard link or atomic replace; bytes on stdout
**Tests:** `tests/test_artifact_publication.py::test_both_artifacts_are_published_and_the_geopackage_identifies_the_published_json` (read first), `::test_publishing_rechecks_a_destination_created_after_planning`, `::test_a_hard_link_commit_never_overwrites_a_destination_created_by_a_racing_writer`; `tests/test_findings_geopackage.py::test_cli_generation_failure_keeps_completed_json_and_verdict`; `tests/test_canonical_json.py`; `tests/test_canonical_json_goldens.py`
**Breakpoints**
- `src/geodit_core/_publication.py:131`: the canonical JSON bytes whose hash the GeoPackage records
- `src/geodit_core/_publication.py:215`: the re-check right before commit
- `src/geodit_core/_publication.py:188`: the wrapped exception and its `__cause__`

**Traps**
- JSON is committed before the GeoPackage starts. A GeoPackage failure leaves the JSON in place (`json_committed=True`) and the CLI exits 5 while reporting the completed Verdict.
- A stream destination (stdout) is unchecked and cannot be rolled back; stdout redirected onto the `--findings` path cannot be detected.
- Without `replace`, `os.link` is the atomic guard against a writer racing the re-check. With `replace`, `os.replace` overwrites whatever is there after the re-check.
- Non-replace publishing needs hard links; a filesystem without them fails as `*_failed`.
- Files are created by `NamedTemporaryFile` (mode 0600) and keep that mode after link or replace, whatever the umask.
- The GeoPackage is written with `sqlite3` and pyproj, not GDAL. Its fixed `last_change` and positional `fid` keep it deterministic for one SQLite build.
- `serialize_validation_result_json` and `publish_validation_result` each build their own projection, so calling both serialises twice.

### Slice 7: Scheduled stress and calibration run

**Trigger:** `.github/workflows/stress-calibration.yaml:5`, cron `23 3 * * 1` (Mondays 03:23 UTC), plus `v*-rc*` tags and manual dispatch. Job `full-ceilings` runs `uv run python tests/stress_runner.py --tier full --case "$CEILING" --output "reports/$CEILING.json"` once per `ResourceBudget` field (14 entries, 7 in parallel)
**Covers:** the compact tier (all 14 cases in one call), run by `tests/test_stress_evidence.py::test_compact_stress_command_emits_blocking_evidence_and_informational_measurements` (`ci_only`)

**Path**
1. `tests/stress_runner.py:218` → `main` (`:150`): `--case` must be a `COMPACT_LIMITS` key (`:153`); without `--worker` the process is the supervisor
2. `tests/stress_runner.py:167` → `environment_report` (`:97`): compares `ExecutionProfile.default()` (`:119`) with `tests/stress_reference.json` (`REFERENCE`, `:26`), then validates the conformance baseline (`:126`, through `tests/support/validation.py:33` and Slices 2–4) to read the compatibility manifest and report native-stack drift. Any exception → `environment_error`, exit 1 (`:142`)
3. `tests/stress_runner.py:172` → one `subprocess.run([sys.executable, __file__, "--worker", …], timeout=2_400)` per case (`:191`)
4. Worker, `tests/stress_runner.py:158` → `check_ceiling` (`:43`): the limit comes from the default profile (full) or `COMPACT_LIMITS`; `generate_workload` (`tests/stress_cases.py:128`: archive `:71`, spatial `:97`, source bytes `:135`, generated GeoPackages) produces exactly `limit` units; other limits are moved out of the way (`tests/stress_runner.py:51`)
5. `tests/stress_runner.py:59` → at ceilings `limit + 1` and `limit`: `validate_through_core_and_cli` (`tests/support/validation.py:83`) runs the core, then the real Click command through `CliRunner`, and requires the same exit code and stdout equal to the canonical bytes; both results must be identical (`tests/stress_runner.py:69`)
6. `tests/stress_runner.py:70` → at `limit - 1`: core and CLI must both fail with `validation_work_limit_exceeded`, naming the field and its configured value (`tests/support/validation.py:143`)
7. `tests/stress_runner.py:84` → observation with elapsed time and `peak_rss_bytes` (`:29`, Linux only)
8. `tests/stress_runner.py:193` timeout, `:197` missing worker output → case failed; `:210` → passes iff the profile matches the reference and every case passed → effect: `reports/<case>.json`, exit 0/1, uploaded as `stress-<case>`

**Data:** `tests/stress_reference.json` (profile `phase01-local-v1`), the conformance baseline package and contract; generated workloads in temp directories (up to hundreds of MiB)
**Side effects:** one child process per case, temp files, the report file; no network; never writes the reference or any golden
**Tests:** `tests/test_stress_evidence.py::test_compact_stress_command_emits_blocking_evidence_and_informational_measurements` (read first), `::test_stress_command_blocks_an_immutable_profile_mismatch`, `::test_baseline_native_failure_preserves_a_failed_report` (the only one the pre-push hook runs)
**Breakpoints**
- `tests/stress_runner.py:59`: workload size, budget and expected Finding count; run a single case in-process with `--worker --tier compact --case <field> --output x.json`
- `tests/support/validation.py:143`: core failure against CLI exit code and stderr at `limit - 1`
- `tests/stress_runner.py:210`: the pass/fail decision

**Traps**
- Blocking: every logical check and the profile match. Informational only: native-stack drift, elapsed time, RSS (`measurements_policy: "informational_no_sla"`).
- One worker per ceiling keeps RSS per case and survives native crashes; an OOM-killed worker leaves no output, so the report holds only its stderr.
- `tests/stress_reference.json` is never updated automatically; recalibrating means a new profile name (`docs/stress-calibration.md`).
- The runner imports `stress_cases` and `support` as top-level modules: it works as `python tests/stress_runner.py` because `tests/` is `sys.path[0]`.
- The `public-behavior` job sets `PYTEST_ADDOPTS` on `pre-commit run --all-files`, but the only pytest hook has `stages: [pre-push]` (`.pre-commit-config.yaml:52`), so that job runs no tests. `linux-quality.yaml` adds its own pytest step for this reason (comment at `:45`–`:46`); `stress-calibration.yaml` does not.

### Slice 8: Linux certification check and engine-build recertification

**Trigger:** CI step "Verify reviewed Linux certification", `uv run --locked python tests/check_linux_certification.py`, at `.github/workflows/linux-quality.yaml:36` and `.github/workflows/stress-calibration.yaml:35`, before any test runs. `--engine-build-drift [--write]` is local only
**Covers:** the pytest flag `--require-linux-certification` (`tests/conftest.py:14`), which CI passes to the full suite

**Path: default check**
1. `tests/check_linux_certification.py:149` → `main` (`:23`); `--write` without `--engine-build-drift` is rejected (`:41`)
2. `tests/check_linux_certification.py:54` → reads `tests/corpus/json_v1/manifest.json` and `tests/conformance/v1/cases.json`
3. `tests/check_linux_certification.py:59` → `validate` on `point.gpkg` + `pass.yml`, always from the real corpus directory (`:60`) → Slices 2–4
4. `tests/check_linux_certification.py:64` → observed compatibility manifest from `serialize_validation_result_json`; `:70` compares the manifest, both certified fingerprints and the platform (Linux, x86_64, little-endian)
5. `tests/check_linux_certification.py:93` → effect: `reports/linux-certification.json`; any diagnostic (`:95`) → exit 1 with a pointer to `docs/linux-certification.md`

**Path: `--engine-build-drift [--write]`**
1. `tests/check_linux_certification.py:44` → `_recertify_engine_build` (`:108`); lazy `from engine_build_drift import prove_engine_build_drift` (`:112`)
2. `tests/engine_build_drift.py:100` → `prove_engine_build_drift` → `_Prover` (`:113`) → `prove` (`:133`); every rewritable golden must be formatted exactly as `json.dumps(indent=2)` (`_load_rewritable`, `:472`)
3. `tests/engine_build_drift.py:145` → `_prove_canonical_corpus`: re-validates every case; `_prove_result_json` (`:327`) substitutes the identity fields (`IDENTITY_FIELDS`, `:32`) into the golden and requires everything else to match (`:345`, `_differences` `:500`); `_prove_canonical_findings` (`:190`)
4. `tests/engine_build_drift.py:218` → `_prove_conformance_corpus`: result cases through core and `CliRunner` (`_prove_result_case` `:238`, `_invoke_cli` `:483`), GeoPackage cells 4, 9, 10 (`:38`, `_prove_findings_geopackage` `:357`); failure cases are proven, never rewritten (`:292`)
5. `tests/engine_build_drift.py:385` → `_prove_certified_manifests`; any diagnostic clears all rewrites (`:108`)
6. `tests/check_linux_certification.py:115` → `proof.write()` only with `--write` and a passing proof (`tests/engine_build_drift.py:68`: re-reads, stages `.<name>.recertified`, then `os.replace`) → effect: rewritten goldens and `reports/engine-build-drift.json`

**Data:** reads the two manifests, the canonical corpus (`tests/corpus/json_v1/`), `tests/corpus/gpkg_v2.json` and `tests/conformance/v1/{packages,contracts,expected-json,expected-findings,expected-errors}`; `--write` rewrites the manifests, `gpkg_v2.json`, `expected-json/` and `expected-findings/`
**Side effects:** report files under `reports/` (gitignored); a multi-file replace in `--write` mode
**Tests:** `tests/test_engine_build_drift.py::test_build_identity_drift_is_proven_and_recertified_exactly` (read first: appends a comment to a copy of `src/` and recertifies), `::test_semantic_drift_is_rejected_and_never_written`, `::test_write_refuses_a_golden_changed_after_the_proof`; `tests/test_linux_certification.py::test_required_certification_cannot_fall_back_to_semantic_goldens`. Both files are `ci_only`, so pre-push never runs them
**Breakpoints**
- `tests/check_linux_certification.py:70`: which manifest section drifted
- `tests/engine_build_drift.py:345`: the golden with substituted identity against the observed result
- `tests/engine_build_drift.py:68`: the files about to be replaced

**Traps**
- The default check never compares golden bytes; the golden tests do, and they are byte-exact only on the certified fingerprint or with `--require-linux-certification` (`tests/test_canonical_json_goldens.py:72`, `tests/test_conformance_corpus.py:91`, `:208`, `:296`). A changed engine build hash silently downgrades them to semantic checks locally; CI's flag turns that into failures.
- Any edit under `src/geodit_core` changes the engine build hash (Slice 4), so the check fails until the goldens are recertified.
- **When a change alters goldens:** run the check; if only `src/geodit_core` changed, run `--engine-build-drift`. Exit 0 means only build identity moved: rerun with `--write` and review that the diff touches only identity fields and their dependent hashes. Any other difference is a behaviour change: follow "Deliberate recertification" in `docs/linux-certification.md`, never `--write`.

### Slice 9: Regenerating the conformance corpus fixtures

**Trigger:** by hand: `bash tests/conformance/v1/generators/setup_zip_producer.sh`, then `uv run python tests/conformance/v1/generators/build_packages.py [--check]` and `build_contracts.py [--check]`. CI only builds the producer (`.github/workflows/linux-quality.yaml:40`, `.github/workflows/stress-calibration.yaml:39`) and runs `--check` through a test
**Covers:** the three generator entry points and the tests that consume their output

**Path**
1. `tests/conformance/v1/generators/setup_zip_producer.sh:9` → `curl` of the zlib-ng 2.3.3 source (network) → `:13` pinned SHA-256 check
2. `tests/conformance/v1/generators/setup_zip_producer.sh:19` → `./configure --static --without-new-strategies`; `:20` `make libz-ng.a`; `:21` `cc … test/minideflate.c` (needs a C compiler)
3. `tests/conformance/v1/generators/setup_zip_producer.sh:23` → effect: `.cache/corpus-producer/zlib-ng-2.3.3/minideflate` (`.cache` is gitignored, `.gitignore:45`)
4. `tests/conformance/v1/generators/build_packages.py:209` → `main` → `build_packages` (`:193`)
5. `tests/conformance/v1/generators/build_packages.py:66` → `_gpkg`: `_write_layer` (`:39`, `pyogrio.raw.write` of `_geometries`, `:25`), then SQLite header bytes patched (`:77`) so the local SQLite version does not leak into the file
6. `tests/conformance/v1/generators/build_packages.py:164` → `_zip`: Shapefiles from the same writer, DBF date pinned (`:177`), members to `_zip_members` (`:84`): compressed by the `minideflate` subprocess (`:97`, `DEFLATER` `:22`) and packed with hand-written ZIP headers; `_rewrite_zip` (`:182`) makes the incomplete and unsafe variants
7. `tests/conformance/v1/generators/build_packages.py:214` → effect: writes `tests/conformance/v1/packages/*`, or with `--check` exits on the first difference (`:216`)
8. `tests/conformance/v1/generators/build_contracts.py:68` → `build_contracts` (`:18`): derives contracts from the hand-written `contracts/reference.yml` with `_replace` (`:12`, exactly one match or `ValueError`) → `:72` writes or checks `contracts/*.yml`
9. `tests/test_conformance_corpus.py:397` → `test_committed_generators_reproduce_inputs_on_certified_stack` runs both generators with `--check` (Linux x86-64 only, `:393`)
10. `tests/test_conformance_corpus.py:97` → every Rule Type is covered and input hashes match `cases.json`; `:121` `test_normative_case_through_public_core_and_real_cli` runs each case through the core and `CliRunner` (`:148`) against `expected-json/`, `expected-findings/` (`_assert_artifact`, `:61`) and `expected-errors/`

**Data:** reads `contracts/reference.yml` and `cases.json`; writes `packages/*` and derived `contracts/*.yml` (not in `--check` mode)
**Side effects:** network download and native build into `.cache`; one `minideflate` process per ZIP member; temp directories
**Tests:** `tests/test_conformance_corpus.py::test_committed_generators_reproduce_inputs_on_certified_stack` (read first), `tests/test_package_generator.py::test_package_check_rejects_compression_drift_without_rewriting_inputs`, `tests/test_conformance_corpus.py::test_normative_case_through_public_core_and_real_cli`
**Breakpoints**
- `tests/conformance/v1/generators/build_packages.py:74`: raw GDAL/SQLite bytes before the header patch
- `tests/conformance/v1/generators/build_packages.py:97`: one member going through the producer
- `tests/conformance/v1/generators/build_packages.py:216`: the first fixture that differs

**Traps**
- Without `--check` the generators overwrite committed binaries. No generator updates the SHA-256s in `cases.json`; those are edited after review.
- Byte-exactness comes from pinned versions plus patching (dates, SQLite header, member order, external deflater), not from the tools. GDAL's output still has to match, so only the locked Linux x86-64 environment reproduces it.
- A missing producer makes `_zip_members` exit with the setup hint (`:86`); the corpus test fails rather than skips.
- Editing `reference.yml` changes every derived contract, its hash in `cases.json`, and the goldens.

### Slice 10: Manual UAT scripts

**Trigger:** by hand, in order: `uv run python scripts/uat/build_uat_package.py TARGET`, `uv run python scripts/uat/run_uat.py TARGET OUT [--geodit "uv run geodit"]`, `uv run python scripts/uat/check_result.py OUT/<id>.json [OUT/<id>.gpkg]`. No CI job or test runs them, and Mypy skips them (`files = ["src", "tests"]`, `pyproject.toml:64`)
**Covers:** the three scripts in `scripts/uat/`

**Path**
1. `scripts/uat/build_uat_package.py:639` → `main` (`:628`) → `build_data` (`:109`): copies the conformance packages, synthesises variant GeoPackages (`gpkg` `:58` → `_write` `:30`) and ZIPs (`shapefile_zip` `:82`), and non-GeoPackage inputs (`:182`); `build_contracts` (`:602`): copies the conformance contracts and writes `VALID_CONTRACTS` (`:246`) and `INVALID_CONTRACTS` (`:403`)
2. `scripts/uat/run_uat.py:21` → module-level argparse (no `main`); `GL = shlex.split(--geodit)` (`:30`); scenarios `S` (`:40`) plus `CONTRACT_CODES` (`:529`) expanded at `:560`
3. `scripts/uat/run_uat.py:591` → `run`: builds `geodit validate … --json … --findings … --status never --error-format json` (`:595`) → `subprocess.run` (`:611`) → Slice 1
4. `scripts/uat/run_uat.py:615` → result scenarios: exit code, Verdict (`:625`), Findings, optional byte comparison with a golden; `:636` → error scenarios: the last stderr line parsed as the JSON diagnostic
5. `scripts/uat/run_uat.py:663` → Markdown table for the results sheet; `:669` totals → exit 1 on any mismatch
6. `scripts/uat/check_result.py:65` → reads the JSON (no BOM, no trailing newline), key sets (`:70`), consistency checks (`:89`, Verdict at `:113`), optional GeoPackage checks (`:141`) → `:188` result, exit 0/1

**Data:** reads `tests/conformance/v1/{packages,contracts,expected-json}`; writes `TARGET/data`, `TARGET/contracts`, `OUT/<id>.json`, `OUT/<id>.gpkg`
**Side effects:** files only, plus one CLI process per scenario
**Tests:** none
**Breakpoints**
- `scripts/uat/run_uat.py:611`: the command and its exit code and stderr
- `scripts/uat/run_uat.py:625`: the document against the expectation
- `scripts/uat/check_result.py:155`: the GeoPackage `validation_result` row

**Traps**
- `check_result.py` copies engine invariants and the result schema by hand (`BLOCKING`, `:55`; the key lists). A schema change fails only a manual UAT run, never CI.
- `run_uat.py` hard-codes exit codes and diagnostic kinds and codes from `src/geodit_cli/_outcomes.py`.
- Some UAT names are Polish (`nie_istnieje`, `scripts/uat/run_uat.py:523`).

## Not traced

- `python -m geodit_cli.main` (`src/geodit_cli/main.py:142`): same path as Slice 1.
- `.github/workflows/portability-smoke.yaml`: runs a fixed subset of tests from Slices 1 and 9 on macOS and Windows; no code of its own.
- `.github/workflows/docs.yaml`: MkDocs build and GitHub Pages deploy; the CLI reference is generated from the Click commands by `mkdocs-click` (`user-docs/cli-reference/index.md:11`).
- `.github/workflows/claude-code-review.yaml`, `claude.yaml`, `claude-dependabot-review.yaml`: run `anthropics/claude-code-action` on PRs and comments; no repository code.
- `.pre-commit-config.yaml` hooks (Ruff, Mypy, pytest on pre-push): tooling, described in `AGENTS.md`.
- `scripts/ralph.sh`: a loop that runs `claude -p` per GitHub ticket; developer automation, not product code.
- `.ua/run_graph.sh`: generated understand-anything tooling.
