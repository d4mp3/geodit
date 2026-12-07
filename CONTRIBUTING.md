# Contributing to Geodit

This guide is for people working on the Geodit engine (`geodit_core`) and CLI
(`geodit_cli`). User-facing documentation lives in `user-docs/` and is published
as the documentation site; see [User documentation](#user-documentation).

## Before your first change

* [`CONTEXT.md`](CONTEXT.md): the domain glossary. Code, tests, issues and documentation use its terms, such as Dataset Artifact, Finding, Verdict and Technical Failure.
* [`standards.md`](standards.md): the engineering standards that reviews check, including the exit codes and the boundary between the CLI and the core.
* [`docs/adr/`](docs/adr/): the architecture decisions and why they were made. A change that contradicts one records a new ADR.
* [`AGENTS.md`](AGENTS.md): the same rules in short form for AI coding agents.

## Architecture overview

* **`geodit_core`**: The validation engine. It contains rules, schemas, geometries, and algorithms. It has no user interface and is meant to be imported programmatically (e.g., inside other systems).
* **`geodit_cli`**: The CLI wrapper. It uses Click to parse command-line arguments, read file inputs, and output reports and logs.

## Tech stack

* **Language:** Python 3.14
* **CLI Framework:** Click
* **GIS stack:** GDAL/OGR (`pyogrio`), GEOS (`Shapely`), PROJ (`pyproj`). The certified Linux versions are listed in [`docs/linux-certification.md`](docs/linux-certification.md); other environments report their actual stack in Result Provenance.
* **Package Manager & Build:** `uv`, pinned in the CI workflows
* **Linting & Type Checking:** Ruff, Mypy (Strict mode)
* **Testing:** Pytest

Exact versions live in `pyproject.toml` and `uv.lock`.

## Development setup

### Prerequisites

For most standard platforms (Linux, macOS, Windows), dependencies like `pyogrio`, `shapely`, and `pyproj` are installed automatically using pre-compiled **binary wheels** that bundle their own compiled C libraries (GDAL, GEOS, PROJ).

System-level GIS libraries are only strictly required as a **fallback** if your platform/architecture does not support binary wheels and you need to compile the packages from source.

### Installation

Use `uv` to quickly initialize your environment and install dependencies:

```bash
# Sync dependencies and create a virtual environment
uv sync --group dev
```

Install the Git hooks once so that every commit runs Ruff and Mypy and every push
runs Pytest:

```bash
uv run pre-commit install
```

## Running tests

Linux compact tests require the `C` and `en_US.UTF-8` locales. On Ubuntu,
provision the latter once with `sudo locale-gen en_US.UTF-8`. Missing locale
setup fails the required environmental determinism probe. See
[bounded isolation and determinism evidence](docs/determinism-evidence.md)
for the tested perturbations and limitations.

On Linux x86-64, first build the pinned corpus ZIP producer (requires a C
compiler, make, curl, tar, and SHA-256 utilities):

```bash
bash tests/conformance/v1/generators/setup_zip_producer.sh
```

This is development tooling for byte-exact fixture regeneration. See the
[producer requirements](tests/conformance/v1/README.md). You can then run the
test suite using `pytest`:

```bash
uv run pytest
```

The pre-push hook skips tests marked `slow` or `ci_only`; CI runs the full suite.

## Certification, conformance and stress

Pull requests and pushes to `main` run the required `linux-certified-quality`
check alongside macOS and Windows portability checks. Linux PR and scheduled/RC
quality jobs block on the reviewed manifest/fingerprint and exact JSON goldens;
see the [certification and recertification procedure](docs/linux-certification.md).
The [Phase 01 conformance corpus](tests/conformance/v1/README.md) adds the
industry-neutral lines-and-points contract, both Dataset Artifact formats,
Rule and failure cases, CLI adapter matrix, and reviewed artifact expectations.

[Scheduled stress and calibration](docs/stress-calibration.md) documents the
weekly and release-candidate CI, full generated ceilings, local reproduction,
and informational native-stack, wall-clock and RSS reports.

## User documentation

The documentation site is built with MkDocs and Material for MkDocs from
`user-docs/`. Only that directory is published; everything under `docs/` stays
internal. The docs tooling is a separate dependency group and is not part of the
Git hooks. The CLI reference is generated from the Click commands, so the
build needs the project installed, not only the docs group. Preview or build
the site with:

```bash
uv run --no-dev --group docs mkdocs serve
uv run --no-dev --group docs mkdocs build --strict
```

The `User documentation` workflow builds the site in strict mode on every pull
request, so broken links, missing pages and pages left out of the navigation
fail CI. Pushes to `main` deploy it to GitHub Pages.

Changes to CLI flags, Rule Types, exit codes or the result and error schemas
update the user documentation in the same pull request.

## CLI behaviour

Validate a local GeoPackage or ZIP containing Shapefiles against an explicitly supplied YAML Validation Contract. Use `-` to read the Dataset Artifact from stdin. A completed validation writes canonical JSON to standard output without prose or a trailing newline.

```bash
uv run geodit validate <path_to_geopackage> --contract <path_to_yaml>

# Short form for interactive use
uv run geodit v <path_to_geopackage> -c <path_to_yaml>

# Read the Dataset Artifact from stdin
cat dataset.gpkg | uv run geodit validate - -c contract.yml

# Request a GIS-readable Findings artifact, including for a clean PASS
uv run geodit validate <path_to_geopackage> --contract <path_to_yaml> \
  --findings findings.gpkg

# Publish canonical JSON to a file and the optional Findings GeoPackage
uv run geodit validate <path_to_geopackage> --contract <path_to_yaml> \
  --json result.json --findings findings.gpkg
```

`--json -` is the default. `--json PATH` leaves stdout empty. Both output files
are staged beside their destinations, synced to disk, verified and published
atomically. Their parent
directories must exist, and the destinations must be distinct regular-file
targets that do not alias an input. Existing files are protected unless
`--replace` is supplied. Canonical JSON is published before `findings.gpkg`;
a later GeoPackage failure leaves the published JSON available.
`--findings` is optional.
The GeoPackage (`artifact_schema_version` 2) contains a one-row result/provenance
table, with the `dataset_artifact_sha256` column, and a Point-or-null Findings
table in the contract's expected CRS whose target kinds match the canonical JSON.
Its result hash identifies the canonical JSON written to the selected destination.
Artifact generation happens after validation and cannot change the completed
Verdict. A writer failure exits with code `5` and reports the completed Verdict
on standard error.

Human status goes to stderr. `--status auto` (the default) displays a start line
and a bounded final report when stderr is a terminal. Use `--status always` to
show it with redirected stderr, or `--status never` to suppress non-error status.
The report shows totals and at most ten Findings, with a pointer to the complete
canonical JSON. Errors always appear on stderr. `--error-format json` emits one
newline-terminated typed diagnostic for runtime and configuration failures;
parser-level usage errors remain plain text. The diagnostic is a
`cli_error_schema_version` 2 document with `exit_code`, `kind`, `code`, `message`,
`suggested_action` and `details`. A Technical Failure diagnostic (kind
`technical_failure` or `interrupted`) also carries its `category`
(`unreadable_input`, `unsupported_format`, `limit_exceeded`, `cancelled` or
`engine_failure`), and its `details` are the core's display-safe facts. A Dataset
Artifact that cannot be read from its path or stdin is kind
`dataset_artifact_access_failure`, code `dataset_artifact_access_failed`.

### Exit codes

* `0` - **PASS**: The completed Validation Result has no blocking Findings.
* `1` - **FAIL**: The completed Validation Result has at least one blocking Finding.
* `2` - **Technical Failure**: The Dataset Artifact could not be read or validation could not complete.
* `3` - **Contract Validation Failure**: The Validation Contract could not be read or is invalid.
* `4` - **Unsupported Format**: The Dataset Artifact content is not a supported format.
* `5` - **Artifact Failure**: Canonical JSON or the requested Findings GeoPackage could not be published.
* `64` - **Usage Error**: Command-line arguments are missing or invalid.
* `130` - **Cancellation**: An interrupt was observed before validation completed.

## Canonical Validation Result JSON

Call `geodit_core.serialize_validation_result_json(result)` after a successful
`validate_dataset_artifact(dataset_artifact_bytes, validation_contract, ...)` call to
obtain the same UTF-8 bytes written by the CLI.
The complete `result_schema_version` 2 document uses RFC 8785 number and string
encoding, controlled ASCII object keys in canonical order, and no BOM, whitespace,
or trailing newline. Diagnostic geometry is Point-or-null in the current Rule catalog.

Result Provenance identifies the Dataset Artifact by `dataset_artifact_sha256` and
names its format in `details.dataset_artifact_format` (`geopackage` or
`shapefile_zip`; the vocabulary stays open for formats such as `geoparquet`). A
Finding's `target.kind` is `dataset`, `layer`, `field` or `feature`. `field_types`
Finding details are format-neutral: `expected_type` and `actual_type` are logical
types (`actual_type` is `null` when the source type has no logical type), and
`actual_source_type` is an object with `name` and a nullable `subtype` in the
vocabulary of the format named in provenance, such as `{"name": "OFTString",
"subtype": "OFSTNone"}` for GeoPackage and Shapefile ZIP. Result schema version 2
replaced version 1 outright; the engine no longer emits version 1 documents.

The Python `ValidationResult` is typed rather than shaped like the document: a
Finding's `target` is a `DatasetTarget`, `LayerTarget`, `FieldTarget` or
`FeatureTarget` (with its feature index), `diagnostic_geometry` is a `Point` or
`None`, `summary` is a `ResultSummary` of counts, and `ResultProvenance` names its
contract identity and Dataset Artifact format as attributes. A field's source type
in Finding details stays a `SourceType` until projection. One result-schema module
projects the typed result into canonical JSON and the Findings GeoPackage.

A `ValidationResult` cannot contradict itself: its constructor raises
`InvalidValidationRequestError` unless the Verdict is FAIL exactly when a Finding is
blocking, the summary counts and each Rule Outcome's `finding_count` match the
Findings, every root-blocking Finding ID names a blocking Finding, and the Rule
Outcomes name each Rule once with every Finding following its Rule's declaration order.

The result schema version is independent of the Validation Contract schema, the
engine release and compatibility fingerprint, the conformance corpus version, and
the Execution Profile. The result schema governs the JSON representation; there
is no separate JSON artifact version. Exact Linux x86-64 examples and their
certified engine fingerprint live in [the JSON corpus](tests/corpus/json_v1/README.md).

### Schema version 2

Schema version 2 is one deliberate break, shipped with engine release `0.2.0`.
`result_schema_version`, the Findings GeoPackage `artifact_schema_version` and
`cli_error_schema_version` are all 2, and none of their version 1 forms is
produced any more. The public names moved to the Dataset Artifact vocabulary
without deprecated aliases: `validate_dataset_artifact` with
`dataset_artifact_bytes`, Result Provenance `dataset_artifact_sha256`, the
Technical Failure codes `dataset_artifact_unreadable` and
`unsupported_dataset_artifact_format`, the CLI's `dataset_artifact_access_failed`
and its `DATASET_ARTIFACT` argument, and `ResourceBudget.max_archive_uncompressed_bytes`.
Exit codes and the Execution Profile format (`execution_profile_schema_version` 1)
are unchanged.

### Publishing from Python

Publish both artifacts from Python in two steps, as the CLI does:

```python
plan = geodit_core.plan_publication(
    "result.json",  # or a binary stream such as sys.stdout.buffer
    findings_destination="findings.gpkg",  # optional
    replace=False,
    inputs=[contract_path],  # destinations must not alias these
)
# ... load the contract, read the Dataset Artifact and validate ...
commit_state = geodit_core.publish_validation_result(plan, result)
```

`plan_publication` checks the destinations before any input is read and raises
`ArtifactGenerationError` code `invalid_artifact_destination` for an unsafe,
existing (without `replace`), aliasing or duplicate destination.
`publish_validation_result` serialises the result once, publishes canonical JSON
and then the Findings GeoPackage, and checks each destination again just before
committing it. A file commit is a hard link without `replace` and an atomic
replacement with it. It returns a `CommitState`. A failure raises
`ArtifactGenerationError` whose `commit_state` and `details` state the Verdict and
which artifacts were committed. The independent test inspector and versioned logical
manifest are in `tests/gpkg_inspector.py` and `tests/corpus/gpkg_v2.json`.

## Execution controls

The public core API requires a positive finite `ExecutionControl.max_elapsed_seconds` and accepts
an optional cancellation token with `is_cancelled()`. `ResourceBudget` rejects a per-item limit
larger than its total with `InvalidValidationRequestError` code `inconsistent_resource_budget`.
`ExecutionProfile.default()` provides the default Execution Profile: the immutable
`phase01-local-v1` budget and a 600-second deadline, which the CLI uses unless told otherwise.
A complete custom JSON profile
can be selected with `--execution-profile profile.json`. It must contain exactly
`execution_profile_schema_version: 1`, a `resource_budget` object with every limit, and an
`execution_control` object with `max_elapsed_seconds`. Profile field names are the core
`ResourceBudget` field names. Use repeatable `--limit FIELD=POSITIVE_INTEGER` and
`--max-elapsed-seconds NUMBER` to override the selected baseline. Invalid or duplicate fields,
incomplete profiles, non-positive values, and inconsistent per-item and total limits exit with
code `64` before reading the Validation Contract or Dataset Artifact. A run that exceeds a limit
or the deadline exits with code `2` and names the core field and its configured value, for
example `[limit=max_findings, configured_value=1]`, or `limit` and `configured_value` in the
`details` of `--error-format json`. The CLI treats
Ctrl+C as cooperative cancellation. Deadline expiry takes precedence if both signals are observed
at one check. Either condition before completion raises a typed Technical Failure and produces no
Validation Result or CLI JSON. Checks run between bounded Python work and after native calls;
they cannot stop a GDAL, GEOS, or filesystem call while it is executing. After the final check and
result commit, a later interrupt cannot change the completed result. Hard time and resource limits
for a process must be enforced by its supervisor.

## Releasing

Releases are published to [PyPI](https://pypi.org/project/geodit/) by
`.github/workflows/release.yaml` through Trusted Publishing; the repository stores no
PyPI token.

1. On `main`, `src/geodit_core/_version.py` holds the version to release. The engine
   version is part of every golden Validation Result (`engine.version`), so a version
   bump changes the goldens. Recertify them in the same pull request with the
   [engine-version-only procedure](docs/linux-certification.md#engine-version-only-recertification).
2. Publish a GitHub Release whose tag is `v` followed by that version, for example
   `gh release create v0.2.0 --generate-notes`. The workflow fails before uploading
   anything if the tag and the built version differ.
3. The workflow builds the sdist and wheel once and uploads them to TestPyPI. Check
   the [TestPyPI page](https://test.pypi.org/project/geodit/), then approve the
   waiting `pypi` deployment to upload the same files to PyPI. The files are then
   attached to the Release.

A published version can never be uploaded again, even after it is deleted from PyPI.
