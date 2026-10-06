# Format-independent core Phase 1 acceptance audit

Audit date: 2026-10-06. Specification: [#67](https://github.com/d4mp3/geolint/issues/67).
Audit ticket: [#91](https://github.com/d4mp3/geolint/issues/91). Audited base:
`4f5d71c` on `refactor/core-architecture`, the last commit of
[#90](https://github.com/d4mp3/geolint/issues/90), plus the gaps this audit
closed in place.

**`geolint_core` and `geolint_cli` meet the Phase 1 specification, except for
the recorded discrepancies.** Every user story, implementation decision and
testing decision below maps to passing implementation, test, conformance or
certification evidence. Where the evidence is only partial, this audit either
closed the gap or recorded it under
[Recorded discrepancies](#recorded-discrepancies). None is waived implicitly.

Three discrepancies fall short of a #67 requirement or a #91 criterion as
written:

- D1, story 12: YAML limits are checked after the event stream is read, not
  while it is read.
- D2: some contracts still end in a Technical Failure instead of a Contract
  Validation Failure.
- D5: one test substitutes a private Rule plan, so the metering clock is not
  strictly the only private patch point.

`geolint contract validate`, `geolint inspect`, `geolint rules list` and the
GeoParquet adapter can build on the deepened seams.

## Audit criteria of #91

| Criterion | Status |
| --- | --- |
| Every story and decision of #67 maps to evidence | Met; see the tables below. Story 12 is partial (D1). |
| The three confirmed defects stay fixed through the core and the CLI | Met; see [The three confirmed defects](#the-three-confirmed-defects). |
| The metering clock is the only private patch point, and no CLI module global is patched | No CLI module global is patched. The only patched private function is the clock, and one private plan substitution remains (D5). See [Patch sites](#patch-sites-in-tests). |
| Deepened modules are named after their domain concepts | Met; see [Module naming](#module-naming). |
| No test asserts internal shapes | Met, with the explicit exceptions in [Internal shapes](#internal-shapes). |
| Every #67 change carries the build-identity proof or a deliberate recertification | Met; see [Per-ticket certification](#per-ticket-certification). |
| Docs use the glossary and state the schema version 2 boundary and the out-of-scope items | Met in the README, `docs/linux-certification.md`, `docs/roadmap.md` and this audit; see D14 for `CONTEXT.md`. |
| Ruff, strict Mypy, the full suite and strict certified Linux conformance are green | Met (E1, E2). |
| Unresolved discrepancies are recorded explicitly | D1–D14. |

## Evidence ledger

| ID | Evidence |
| --- | --- |
| E1 | Commit quality gate on the audit commit: Ruff, strict Mypy and the complete pytest suite with `--require-linux-certification`, so golden tests compare exact bytes. |
| E2 | Strict certified Linux conformance: `uv run --locked python tests/check_linux_certification.py` passes on the baseline fingerprint `77287b4f…` and, after this audit's build-identity recertification, on `135e2def…`. |
| E3 | Build-identity-only proof per ticket, in `docs/evidence/issue<N>-engine-build-drift.json`; see [Per-ticket certification](#per-ticket-certification). |
| E4 | Five independent area audits (Validation Contract, Technical Failures and CLI, results and publication, metering/adapters/facts, testing/naming/docs). Each ran the focused tests it cites. |
| E5 | Direct probes made by this audit: the parsing cost of deep flow nesting, and core YAML tags on the wrong node kind (D1, D2). |

Tests are cited as `file::test`. Unless stated otherwise, each one passes in E1.

## The three confirmed defects

| Defect | Public core | CLI (`CliRunner`) |
| --- | --- | --- |
| YAML depth: 600 nested flow sequences crashed with `engine_internal_error` | `test_contract_yaml_gate.py::test_nesting_beyond_the_depth_limit_is_reported_with_the_other_contract_diagnostics[flow-sequences-600]` and `[...-1000]`, flow and block sequences and mappings | `test_contract_yaml_gate.py::test_six_hundred_nested_flow_sequences_fail_contract_validation_through_the_cli` (exit 3, `container_depth_exceeded`) |
| Finding limit redaction: `--limit max_findings=1` showed "Validation could not complete." | `test_resource_limit_failures.py::test_findings_are_charged_one_by_one_up_to_the_finding_limit`, `test_resource_budgets.py::test_findings_are_accepted_at_equality_and_never_truncated` | `test_cli_presentation.py::test_a_limit_failure_names_the_limit_and_its_configured_value[_two_missing_layers-max_findings]` and the spatial candidate-pair case, text and JSON |
| Contract path drift: a misspelled `line_layer` was reported at `config.<field>` | `test_display_safe_contract_diagnostics.py::test_misspelled_line_layer_is_reported_at_the_declared_field_by_core_and_cli` | Same test, plus `::test_cli_paths_name_every_declared_field[max_distance_m/null_policy/bbox]` |

## User stories

### Validation Contract (1–10)

| # | Implementation | Evidence |
| --- | --- | --- |
| 1 | `geolint_cli/_inputs.py` `capture_contract` loads once; `main.py` passes the checked contract to validation | `test_cli_validation.py::test_validate_parses_and_plans_the_contract_exactly_once`, which now observes only public functions |
| 2 | `validate_dataset_artifact` takes a checked `ValidationContract` | `test_public_validation_boundary.py::test_one_checked_contract_validates_many_dataset_artifacts_like_a_fresh_load` |
| 3 | `_validation_contract/__init__.py`, with the identity hashed in `_loading.py` | `test_public_contract_loading.py::test_valid_contract_exposes_its_content_identity_and_contract_details` and the two identity tests beside it |
| 4 | `_provenance.py` reads identity from the checked contract; the contract is hashed nowhere else | Provenance assertion in the reuse test above |
| 5 | `isinstance` gate in `geolint_core/__init__.py` | `test_public_validation_boundary.py::test_only_a_checked_validation_contract_is_accepted`; see D3 |
| 6 | Raised only from `_validation_contract/_loading.py`, `_plan.py` and `_contract_validation_failure.py` | `test_contract_failure_parity.py::test_core_and_cli_report_the_same_contract_validation_failure[structural/contract-and-rule-declaration/plan]` |
| 7 | Diagnostics sorted by path and code in `_contract_validation_failure.py` | `test_rule_type_diagnostics.py`, conformance `contract_first` and `invalid_contract` goldens. The reordering by display-safe paths was a deliberate change in #77. |
| 8 | Needs declare their code and message in `_validation_contract/_needs.py` | `test_contract_schema.py::test_a_rule_with_an_invalid_declaration_still_triggers_its_needs`, `::test_no_contract_loading_code_names_a_rule_type` |
| 9, 10 | `load_validation_contract(bytes)` takes no Execution Control, and nothing sits between parsing and planning | Every public loading test; `test_public_contract_loading.py::test_planning_diagnostics_are_contract_validation_failures` |

### Untrusted YAML and the contract schema (11–16)

| # | Implementation | Evidence |
| --- | --- | --- |
| 11 | `_untrusted_yaml.py`: a non-recursive inspection, and construction cut at the depth limit | Flow and block sequences and mappings at the limit, one above, 600 levels and further (`test_contract_yaml_gate.py`; flow mappings added by this audit) |
| 12 | Every structural limit is checked on a flat event table before any construction | `test_validation_contract_loading.py` safeguards and forbidden features (merge keys and duplicate anchors added by this audit), `test_generated_contract_safeguards.py` below, at and above each limit. Limits are checked after the event stream is read, not while it is read: see D1. |
| 13 | `read_untrusted_yaml` returns `_YamlDocument` or `_YamlRejection` and owns the structural codes | Public loading tests; no structural code is listed outside the gate |
| 14 | Root and Rule header fields declared in `_validation_contract/_schema.py` | `test_contract_schema.py::test_root_and_rule_header_fields_are_declared_by_the_contract_schema` |
| 15 | Byte limits applied in the schema walk; none remain in `_rule_types` | `test_generated_contract_safeguards.py` `text_too_large` and `identifier_too_large` cases |
| 16 | `_validation_contract/_boundary.py` parses the WKT once and reuses the geometry | `test_boundary_validation.py`; verified by inspection |

### Technical Failures and diagnostics (17–25)

| # | Implementation | Evidence |
| --- | --- | --- |
| 17 | `_presentation.py` `emit_error` bounds messages and never redacts them | Finding limit defect row above |
| 18 | `_schema.py` `display_path` | Path drift defect row above |
| 19 | `_technical_failure.py` maps each code to one category | `test_technical_failures.py::test_every_technical_failure_code_maps_to_exactly_one_category` |
| 20 | One fixed message per code | `test_technical_failures.py::test_every_technical_failure_code_has_one_fixed_message` and the display-safe text test |
| 21 | `_metering.py` limit details | Every `over_limit(...)` assertion; CLI rows above; `test_execution_control.py::test_cli_reports_an_exceeded_deadline_with_its_configured_value` (added) |
| 22 | `<field>` and `<key>` placeholders | `test_display_safe_contract_diagnostics.py::test_undeclared_keys_appear_in_paths_only_as_the_placeholder` |
| 23 | The CLI renders core diagnostics directly | `support/validation.py` asserts that the CLI and the core agree on kind, code, message and details |
| 24 | `TechnicalFailure` is a structured public error | `test_technical_failures.py::test_technical_failure_has_no_separate_diagnostic` |
| 25 | Limit facts name the limit | The [limit matrix](#limit-matrix). This audit made the candidate-pair tests in `test_endpoint_near_feature.py` assert the limit that fired, where before they asserted only the code. |

### CLI outcome classification and inputs (26–32)

| # | Implementation | Evidence |
| --- | --- | --- |
| 26 | `geolint_cli/_outcomes.py` `ExitCode` and category mapping | `test_cli_outcomes.py` drives every outcome; `test_conformance_adapter.py::test_adapter_matrix_has_unique_scenarios_and_all_exit_policies` |
| 27 | Each exit code and suggested action is written once in `_outcomes.py` | `test_cli_outcomes.py` |
| 28 | `main.py` is a single parse → run → render callback; `_interrupts.py` `cancellation_on_interrupt` | `test_cli_outcomes.py::test_an_interrupt_before_completion_exits_130`, `test_execution_control.py::test_cli_interrupt_exits_without_json` |
| 29 | `_inputs.py` | `test_cli_outcomes.py::test_a_dataset_artifact_access_failure_exits_2`, `::test_a_contract_access_failure_exits_3`, `test_cli_execution_profile.py::test_stdin_read_is_bounded_by_effective_source_limit` |
| 30 | `cli_error_schema_version` 2 document | Conformance `expected-errors/*.json` |
| 31 | No test patches a CLI module global | [Patch sites](#patch-sites-in-tests) |
| 32 | `support/validation.py` imports `classify_failure` and `verdict_exit_code` and passes budgets through unchanged | Conformance and budget suites |

### Results, projection and schema version 2 (33–43)

| # | Implementation | Evidence |
| --- | --- | --- |
| 33 | `_validation_result.py` targets | Rule Type tests assert `FeatureTarget(...)` and the other targets |
| 34 | `ValidationResult.__post_init__` | `test_validation_result_invariants.py`; see D4 for Rule Outcome coverage |
| 35 | `_result_schema.py` | `test_canonical_json.py`, `test_findings_geopackage.py::test_corpus_findings_projection_is_logically_complete`; see D8 |
| 36 | `_result_schema.py` builds provenance once | Same GeoPackage test: the provenance column equals the JSON provenance |
| 37–41 | Renames, `dataset_artifact_format`, `dataset` target, format-neutral `field_types` details | Strict v2 goldens; `test_canonical_json.py::test_findings_target_the_dataset_and_name_source_types_in_the_artifact_format` |
| 42 | Deliberate recertification in #89 | `docs/evidence/issue89-linux-certification.json`, `issue89-retired-v1-certification.json` |
| 43 | `DATASET_ARTIFACT`, help text and suggested actions | `test_bootstrap.py::test_cli_validate_help_uses_subcommand_contract`, `test_console_script.py` |

### Metering (44–50)

| # | Implementation | Evidence |
| --- | --- | --- |
| 44 | `_metering.py` `_Meter`, `_RuleMeter` | `test_resource_limit_failures.py::test_the_earliest_exceeded_reading_limit_fails_the_run` |
| 45 | `_execution_profile.py` per-item ≤ total check | `test_public_validation_boundary.py::test_resource_budget_per_item_limit_may_equal_but_not_exceed_its_total` |
| 46 | Field names, including `max_archive_uncompressed_bytes` | `test_cli_execution_profile.py::test_resource_budget_fields_are_named_as_in_the_execution_profile` |
| 47 | `ExecutionProfile.default()`; the CLI and the stress runner start from it | `test_public_validation_boundary.py::test_default_execution_profile_is_the_named_baseline_budget_with_a_600_second_deadline`, `test_stress_evidence.py` |
| 48 | Every charge calls `charge_work` first | `test_execution_control.py::test_every_interruption_check_of_rule_evaluation_observes_cancellation` (added), plus the native-read tests |
| 49 | Charging order kept | Reading-limit ladder for both adapters; `test_spatial_candidate_pairs_are_charged_per_rule_and_in_total` |
| 50 | `_metering._clock` is the only time source in `src/` | `test_execution_control.py`, including the deadline boundary pair `::test_a_run_just_before_its_deadline_completes` and `::test_a_run_that_reaches_its_deadline_exceeds_it` (added) |

### Dataset Artifact adapter seam (51–55)

| # | Implementation | Evidence |
| --- | --- | --- |
| 51 | `_dataset_artifact/_adapter.py` states the obligations | `test_adapter_conformance.py` runs a test-only minimal adapter that supplies only the seam |
| 52 | `_dataset_artifact/__init__.py` and `_canonical.py` | `test_adapter_conformance.py::test_equivalent_inputs_read_into_the_same_dataset_model[geopackage,shapefile_zip,minimal]` |
| 53 | `_ogr.reading_errors_translated`; adapters raise `_DatasetArtifactReadingError` | `test_adapter_conformance.py` unreadable cases. A text `srs_id` escaped as `engine_internal_error`; this audit closed that gap: `test_geopackage_ingestion.py::test_public_validation_rejects_a_geometry_column_registered_with_a_text_srs_id`. |
| 54 | Unconvertible and mistyped values give `dataset_artifact_unreadable` | `test_adapter_conformance.py::test_an_unreadable_value_fails_only_a_rule_that_reads_it[mistyped,unconvertible]` |
| 55 | Adapter conformance suite | `test_adapter_conformance.py` (equal models, same failure codes, declared counts charged first) |

### Artifact publication (56–61)

| # | Implementation | Evidence |
| --- | --- | --- |
| 56 | `_publication.py` `_publish_file`: stage, fsync, verify, re-check, link or replace, clean up | `test_artifact_publication.py::test_each_staged_file_is_synced_to_disk_before_it_is_committed[json,findings]`; see D10 |
| 57 | One serialisation per publication | `test_artifact_publication.py::test_both_artifacts_are_published_and_the_geopackage_identifies_the_published_json` |
| 58 | `plan_publication` runs before input capture | `test_cli_execution_profile.py::test_output_preflight_precedes_contract_content_failure`, `test_cli_artifact_publication.py` |
| 59 | `plan_publication` and `publish_validation_result` are public | `test_artifact_publication.py` |
| 60 | `CommitState`, `ArtifactGenerationError.commit_state` | `test_cli_outcomes.py::test_a_findings_publication_failure_exits_5_with_the_json_committed` |
| 61 | Kinds share one protocol | Design only; see D9 |

### Facts and configuration field roles (62–68)

| # | Implementation | Evidence |
| --- | --- | --- |
| 62 | `_facts.py` settlement, documented at `_RuleRun.emit` | `test_rule_dependency_planning.py::test_a_finding_on_one_field_withholds_only_the_rules_that_require_that_field` |
| 63 | `_RuleRun` hands out eligible features and usable geometry; consuming Rules have no assertions | `test_rule_run.py::test_a_rule_cannot_read_data_whose_fact_it_does_not_require` |
| 64 | `_RuleRun.expected_crs` enforces its need | `test_rule_run.py::test_a_rule_cannot_read_a_contract_value_its_rule_type_does_not_declare[expected_crs]`; see D5 |
| 65 | In-memory Datasets | `test_rule_dependency_planning.py` |
| 66–68 | `_validation_contract/_specification.py` roles; `_rule_types/_rule_type.py` derivation | `test_rule_type_registry.py::test_configuration_roles_derive_selector_facts_and_visible_layers`, `::test_every_rule_type_has_its_derivation_written_out` |

### Testing and navigation (69–74)

| # | Implementation | Evidence |
| --- | --- | --- |
| 69 | Rule Type tests use `support.validation.evaluate` on in-memory Datasets, with no GDAL | `test_dataset_evaluation.py::test_an_in_memory_dataset_evaluates_to_the_result_of_its_geopackage` |
| 70 | `tests/support/contracts.py`, `dataset_artifacts.py`, `workloads.py` | All suites |
| 71 | Per-ticket proofs | [Per-ticket certification](#per-ticket-certification) |
| 72 | Public types live outside the root | `test_package_structure.py::test_no_internal_module_imports_from_the_package_root`; the lazy-import probe now also covers NumPy and pyogrio |
| 73 | Module names | [Module naming](#module-naming) |
| 74 | `CONTEXT.md` defines Execution Profile and has no `delivery_package` note | Inspected |

## Implementation and testing decisions

Implementation decisions:

| Decision | Status |
| --- | --- |
| Order of work and byte gates | Met. See [Per-ticket certification](#per-ticket-certification). |
| Validation Contract interface, execution controls, pipeline, phased reporting and needs | Met (stories 1–10). |
| Untrusted-YAML gate | Met, except that limits are enforced after the event stream is read rather than while it is read (D1). |
| Contract schema; package structure | Met (stories 14–16, 72). |
| Technical Failure categories, messages, facts and diagnostic paths | Met (stories 17–25). |
| CLI rendering | Met. The CLI has no message allowlist, limit-message pattern or path-segment allowlist. It keeps generic bounding plus a code-shape guard. |
| Outcome classification, commands, local input capture, precedence | Met (stories 26–32). |
| Typed results and constructor invariants | Met; the fifth invariant is bounded as D4 describes. |
| Projection | Met, with D8. |
| Metering: ownership, charging, default Execution Profile, clock, inconsistent budgets, field names | Met (stories 44–50). |
| Dataset Artifact seam: core side, adapter obligations, OGR family, codes | Met (stories 51–55). |
| Publication: two steps, one serialisation, one atomic protocol, public surface | Met (stories 56–61), with D9 and D10. |
| Fact module, guaranteed data, no lattice | Met (stories 62–65). |
| Configuration field roles, derivation, explicit text, self-test | Met (stories 66–68). |
| Result schema version 2: renames, no aliases, minor bump to `0.2.0`, document, artifact, CLI, v1 retired, certification and docs | Met (stories 37–43); README, roadmap and certification docs updated by this audit. |

Testing decisions:

| Decision | Status |
| --- | --- |
| What a good test is | Met. Explicit exceptions are listed in [Internal shapes](#internal-shapes). |
| Seam 1: the public `geolint_core` interface | Met. This audit added a flow-mapping depth case, merge-key and duplicate-anchor cases, the deadline boundary pair and interruption during Rule evaluation. |
| Seam 2: the Click CLI | Met. This audit added the deadline Technical Failure through `CliRunner`. |
| Seam 3: the Dataset model | Met (stories 55, 65, 69). |
| Tests to rewrite or remove | Met. This audit removed the last private patch of contract loading. |

## Limit matrix

Each limit has a test showing that equality passes and that one above fails, naming the limit and its configured value.

- The source, archive, Layer, field, feature, coordinate and variable-width limits are covered by the reading-limit ladder and the generated budget suites in `test_resource_budgets.py` and `test_resource_limit_failures.py`.
- `max_findings` is covered by the two Finding-limit tests named above.
- Both candidate-pair limits are covered by `test_endpoint_near_feature.py` and `test_resource_limit_failures.py`.
- The deadline is covered by `test_execution_control.py::test_a_run_just_before_its_deadline_completes` and `::test_a_run_that_reaches_its_deadline_exceeds_it`, which this audit added. The deadline is the one exception to "equality passes": reaching it already exceeds it.

## Per-ticket certification

#67 work landed as commits on `refactor/core-architecture`, not as GitHub pull requests. Each commit carries the evidence its ticket asked for. A commit that changes `geolint_core` changes the engine build identity, so it carries a proof; any other commit leaves the certified identity, and therefore certification, unchanged.

| Ticket | Kind | Evidence |
| --- | --- | --- |
| #68, #70, #75, #76, #78, #79, #81, #83, #86, #87 | Byte-preserving | `issue<N>-engine-build-drift.json` (passed, 167 identity fields) |
| #69, #71, #72, #73 | Tests and docs only | `geolint_core` untouched; identity and goldens unchanged |
| #85 | CLI only | `geolint_core` untouched; CLI error goldens unchanged |
| #74 | Deliberate: over-deep YAML | No golden covers it, so the identity proof applies (`issue74-…`); the change is proven by the depth tests |
| #77 | Deliberate: display-safe paths and their order | `contract_first` and `invalid_contract` CLI error goldens recertified, as stated in #77; identity proof `issue77-…` |
| #80, #88 | Deliberate for Python callers only | Identity proofs `issue80-…`, `issue88-…`; certified outputs unchanged |
| #82 | Deliberate: unified unreadable-value code | No golden covers it; identity proof `issue82-…`; commit note |
| #84 | Deliberate: Technical Failure messages and facts | Four CLI error goldens recertified (commit note); identity proof `issue84-…` |
| #89 | Deliberate: result schema version 2 | `issue89-linux-certification.json`, `issue89-retired-v1-certification.json`, plus `issue89-engine-build-drift.json` |
| #90 | Deliberate: Dataset Artifact vocabulary | `issue90-linux-certification.json`, `issue90-engine-build-drift.json` |
| #91 | This audit | `issue91-engine-build-drift.json`. It covers the module rename and the GeoPackage `srs_id` translation, a deliberate change that no golden covers. |

## Patch sites in tests

No test patches a `geolint_cli` module global. The metering clock (`geolint_core._metering._clock`) is the only private function a test patches.

One private substitution remains outside `monkeypatch`: `test_rule_run.py` rebuilds a checked contract with a private Rule plan (D5). This criterion is therefore not met strictly.

Every other substitution is public or outside GeoLint:

- **Public core functions**, used to simulate an engine-internal failure:
  - `geolint_core.validate_dataset_artifact` in `test_cli_outcomes.py` and `test_cli_presentation.py`;
  - `geolint_core.publish_validation_result` in `test_cli_presentation.py`, for a serialisation failure that no real input can cause.
- **One public core function, used for a reason other than an engine failure**: `test_cli_presentation.py` patches `validate_dataset_artifact` to inject a Dataset-target Finding. No built-in Rule emits one (D6).
- **Counting wrappers** around `load_validation_contract` and `validate_dataset_artifact`, in `test_cli_validation.py`. They replace the old private patch. They count calls and do not simulate a failure (D6).
- **Third-party and standard-library boundaries**, used to inject faults that real files cannot produce deterministically (D7):
  - `pyogrio.raw.read`, `pyogrio.read_info`, `pyogrio.list_layers`;
  - Shapely `STRtree.query_nearest`;
  - `click.get_binary_stream`;
  - `os.replace`, `os.link`, `os.fsync`;
  - `Path.rglob`, `tempfile.tempdir`, `sys.argv`.

## Internal shapes

No test asserts fact tables, meter totals, YAML events or Rule plan internals. These internal touches are accepted explicitly:

- `test_rule_type_registry.py` asserts each Rule Type's derived facts, selector and visible Layers, as story 68 requires.
- `test_contract_schema.py` asserts the declared root and Rule header fields (story 14), and checks by AST that contract loading names no Rule Type (story 8).
- Seam 3 tests import the in-memory Dataset builder, the internal evaluation entry, the meter and the adapter seam types, as the spec allows.
- `test_rule_run.py` substitutes a Rule Type's `evaluate` through the checked contract's plan (D5).

## Module naming

| Concept | Module |
| --- | --- |
| Validation Contract | `_validation_contract/` (schema, needs, plan, Boundary, specification, loading), `_untrusted_yaml.py` (the gate) |
| Contract Validation Failure | `_contract_validation_failure.py`. It was `_diagnostics.py` until this audit renamed it. |
| Technical Failure | `_technical_failure.py` |
| Execution Profile | `_execution_profile.py` (core and CLI), `_metering.py` |
| Dataset Artifact | `_dataset_artifact/` (adapter seam, canonicalisation, OGR family, GeoPackage, Shapefile ZIP), `_dataset.py` |
| Finding | `_findings.py`, `_findings_geopackage.py` |
| fact | `_facts.py` |
| publication | `_publication.py` |
| Validation Result and result schema | `_validation_result.py`, `_result_schema.py` |
| CLI outcomes and inputs | `geolint_cli/_outcomes.py`, `_inputs.py`, `_interrupts.py` |

`_result_assembly.py` and `_validation.py`, which holds the internal evaluation entry, predate Phase 1 and were not deepened by it (D11).

## Gaps closed by this audit

- The CLI parse-once test observed private loading functions. It now observes only `load_validation_contract` and `validate_dataset_artifact`.
- A GeoPackage geometry column registered with a non-integer `srs_id` raised `engine_internal_error`. It now raises `dataset_artifact_unreadable`. This is a deliberate change, story 53.
- Candidate-pair limit tests now assert the limit that fired (story 25).
- New tests:
  - the deadline boundary pair;
  - cancellation at every interruption check of Rule evaluation;
  - the deadline Technical Failure through the CLI;
  - deep flow mappings, merge keys and duplicate anchors.
- The lazy-import probe also asserts that NumPy and pyogrio stay unloaded.
- `_diagnostics.py` was renamed `_contract_validation_failure.py`.
- Documentation:
  - the README states the schema version 2 boundary and links this audit;
  - the roadmap lists the Phase 1 out-of-scope items;
  - `docs/linux-certification.md` states that the `v1` directories hold schema version 2 goldens;
  - `docs/phase01-acceptance.md` no longer cites schema v1, engine `0.1.0`, `gpkg_v1.json` or the package target;
  - `standards.md`, ADR 0001, the conformance README and the determinism evidence use "Dataset Artifact".

## Recorded discrepancies

None of these blocks acceptance. Each one is recorded so that it is not waived implicitly.

**D1. The YAML gate checks structural limits after reading the event stream, not while reading it.**
- It still checks them before any construction, so no depth or node count can exhaust the interpreter stack.
- Over-deep nesting is reported together with the contract's other diagnostics. That needs the whole stream, and #74 required those diagnostics to stay unchanged.
- PyYAML's scanner, however, needs about 1 ms per level of flow nesting. 8,000 levels take about 8 s (E5), so a contract near the 1 MiB source limit could take minutes to reject, and contract loading has no deadline.
- Stopping the stream at the first over-deep node would change phased reporting, which #67 puts out of scope. This needs its own decision.

**D2. A core tag on the wrong node kind or value raises `engine_internal_error` instead of a Contract Validation Failure (E5).**
- Examples are `!!map x`, `!!int abc` and `!!null [1]`.
- `_untrusted_yaml.py` keeps PyYAML's constructor failure on purpose, and no test pins the behaviour.
- Making it a Contract Validation Failure means choosing a diagnostic code and message, a deliberate contract-author-visible change.

**D3. `ValidationContract` can be constructed by hand.**
- It is a frozen dataclass whose plan and parsed contract are private fields.
- Validation rejects anything that is not a `ValidationContract`, but it cannot tell a forged instance from a loaded one.

**D4. The constructor cannot fully check that Rule Outcomes cover the declared Rules.**
- A `ValidationResult` does not carry its Validation Contract.
- The constructor therefore rejects duplicate Rule Outcomes, Findings of Rules without an outcome, and Findings out of declaration order. It cannot detect a missing Rule Outcome, including an empty tuple.

**D5. `test_rule_run.py` substitutes a Rule Type's `evaluate` through the checked contract's private plan.**
- It uses `dataclasses.replace` on `ValidationContract._plan` and on each `_PlannedRule`.
- The run object's guards protect against a defective Rule Type. No built-in Rule Type is defective, so only a substituted Rule Type can reach them.
- The test asserts the public Technical Failure code. It also asserts that the cause is an `AssertionError` carrying the guard's message, which is internal.
- Closing this needs a test-only Rule Type seam in the registry or the evaluation entry, which no production code needs.

**D6. Two CLI tests patch public core functions for a purpose other than simulating an engine-internal failure.** #67 allows such a patch only to simulate an engine-internal failure.
- `test_cli_presentation.py` patches `validate_dataset_artifact` to render a Dataset-target Finding.
  - No built-in Rule emits one, so no real input can produce it.
  - The same projection is proven through the core by `test_conformance_corpus.py::test_public_artifact_projection_supports_dataset_finding_target`.
- `test_cli_validation.py` wraps `load_validation_contract` and `validate_dataset_artifact` to count calls. This proves the CLI reads the contract once (story 1) without observing private loading.

**D7. Fault-injection tests patch third-party and standard-library calls (pyogrio, Shapely, os).**
- These are not GeoLint privates, but they tie those tests to which library calls the adapters make.

**D8. The CLI status preview spells target kinds and `feature_ref` itself (`geolint_cli/_presentation.py`).**
- It does not use the result-schema module.
- The GeoPackage table identifiers and `gpkg_contents` rows live in `_findings_geopackage.py`.

**D9. A new artifact kind reuses the publication protocol, but still needs its own `ArtifactKind`, `CommitState` field and CLI suggested action.**

**D10. Publication does not fsync the parent directory after commit.**
- The six-step protocol of #67 is met.
- A crash right after a reported success could still lose the directory entry on some filesystems.

**D11. Generic module names remain outside the deepened seams.**
- `_result_assembly.py` and `_validation.py` (the internal evaluation entry) keep their names.
- So do internal test names: the `package` key in `tests/conformance/v1/cases.json`, the `packages/` directory, `build_packages.py`, and `delivery_path` variables.

**D12. A cancelled run (exit 130) reuses the suggested action "Inspect the Dataset Artifact and execution limits."**

**D13. The merge-key diagnostic fires for the wrong form.**
- A plain `<<` key resolves to YAML's merge tag, so the gate reports it as `invalid_mapping_key` ("mapping keys must be strings").
- Only a quoted `'<<'`, which is an ordinary text key, gets `forbidden_yaml_alias` with "must not use merge keys".
- Both inputs are rejected. #74 required the codes and messages to stay as they were, and `test_validation_contract_loading.py` pins both.

**D14. `CONTEXT.md` states neither the schema version 2 boundary nor the out-of-scope items.**
- `CONTEXT.md` is the glossary. It uses the glossary vocabulary and defines Execution Profile, which is what story 74 asks of it.
- The schema version 2 boundary is stated in the README and `docs/linux-certification.md`. The Phase 1 out-of-scope items are stated in `docs/roadmap.md` and below.

## Out of scope

The Phase 1 out-of-scope items of #67 are listed in the [roadmap](roadmap.md). None of them is implemented:

- the CLI exposes only `validate` and its alias;
- no pyarrow dependency or GeoParquet adapter exists;
- no adapter reads a Live Dataset or a remote source, and there is no
  alternative execution backend or pushdown;
- there is no Run Record, JSON Schema export or fact-prerequisite lattice;
- diagnostic messages are not templated;
- phased Contract Validation Failure reporting is unchanged;
- no deprecated alias or schema version 1 output remains;
- no web product code exists in this repository.
