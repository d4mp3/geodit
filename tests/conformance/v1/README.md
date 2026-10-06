# Phase 01 conformance corpus v1

`cases.json` is the normative compact core and CLI matrix. Each case has a stable
identity, purpose, coverage obligations, exact SHA-256 identities for its
Dataset Artifact and Validation Contract bytes, applicable surfaces, and one
expected outcome family. Completed results reference byte-exact canonical JSON
and a logical Findings GeoPackage manifest. Failures reference a bounded
structured CLI diagnostic. `adapter_matrix.json` covers transport, command
alias, output destinations, status, and the eight exit codes without repeating
every Rule case across every CLI option.

The accepted `geolint-phase01-reference` Validation Contract uses generic
`lines` and `points` layers and a non-rectangular EPSG:2180 WKT Boundary. It
declares all eleven built-in Rules. The two
baseline Dataset Artifacts contain semantically equivalent features in GeoPackage and
Shapefile ZIP form. Focused variants change one fact at a time; contract
variants are derived from the reference. All committed inputs are immutable
test data. The generators have `--check` modes and are never run as test setup.
The package generator pins the reviewed SQLite producer-version header and DBF
update date so local SQLite patch versions and the current day cannot change
input identities. These metadata adjustments preserve source attributes and
geometry and reproduce the committed bytes without regenerating goldens.

Byte-exact input production is supported on Linux x86-64 with CPython 3.14.5
and `uv sync --locked`. Before running the full suite or package generator,
build the separate ZIP producer once (requires Bash, curl, SHA-256 utilities,
tar, make, and a C compiler):

```sh
bash tests/conformance/v1/generators/setup_zip_producer.sh
uv run python tests/conformance/v1/generators/build_packages.py --check
```

The setup verifies the zlib-ng 2.3.3 source checksum and builds its static
`minideflate` tool with additional deflate strategies disabled. It installs
only under the ignored `.cache/corpus-producer/` directory. The generator uses
raw deflate at level 6, memory level 8, and window bits -15, with fixed classic
ZIP headers, ASCII member names, Unix regular-file permissions, and no extras
or comments. Both Shapefile ZIP variants and their derived archives use this
producer, independently of Python's compression library. Setup does not alter
reviewed inputs; generation in `--check` mode only compares bytes.

The regression runs on Linux x86-64 even when the engine compatibility
fingerprint changes: producer drift must fail, never silently skip. A missing
producer also fails with the setup command. macOS/Windows smoke jobs consume
the reviewed Dataset Artifacts without claiming byte-exact regeneration. See the
[producer diagnosis](../../../docs/phase01-package-producer.md) for the original
failure, archive comparison, compatibility assumptions, and verification.

On the certified Linux fingerprint, the suite compares exact canonical JSON
bytes and hashes. On other supported stacks, it verifies Verdicts, Findings,
Rule Outcomes, CLI agreement, artifact rows, and same-environment repeatability.
The independent `gpkg_inspector.py` projects SQLite structure, constraints,
rows, and geometry into logical values. The suite compares those values with
the committed manifests; it does not hash whole GeoPackage output files.

`cases.json` also names exact focused pytest cases that carry the larger
safeguard, resource, spatial, signal, and CLI policy obligations. The full
quality gate runs them with the normative corpus. Those generated or
host-sensitive inputs stay outside the small committed normative binaries.
Rule Type cases evaluate in-memory Datasets, without Dataset Artifacts or the
CLI; how an adapter reads a format is proven at Dataset Artifact reading, by
`test_adapter_conformance.py` and the per-adapter ingestion tests.
Generated Dataset Artifact and Resource Budget cases use `support/validation.py` to
exercise the same inputs through the public core and CLI, comparing canonical
results or typed failure families. Generated contract cases run through public
contract loading; a smaller parity set proves that the core and the CLI report
the same Contract Validation Failure.
Engine-fault cases inject failures at the native reader boundary while keeping
the core and CLI real; process-control exceptions remain outside the engine
error wrapper.
The `dataset` target kind is accepted by the Findings GeoPackage schema; no
Phase 01 built-in Rule currently emits a Finding about the Dataset as a whole.
The corpus therefore exercises layer, field, and feature Findings through core
and CLI, and checks `dataset` target support at the artifact schema boundary.
Its goldens are certified for result schema version 2 and Findings GeoPackage
artifact schema version 2; the corpus version stays 1 because its inputs did
not change.

## Reviewing a change

1. Change a generator or the reference contract deliberately, then inspect
   the affected binary, YAML, JSON, and logical artifact diffs.
2. Update exact input and expected-output hashes in `cases.json` only after
   the changed behavior has been reviewed against the issue decisions.
3. Run `build_packages.py --check` and `build_contracts.py --check` on the
   certified stack. Do not regenerate goldens as an ordinary test action.
4. Run the focused corpus tests and the repository's commit quality gate.

Corpus version, Validation Contract schema version, Validation Result schema
version, Findings GeoPackage artifact schema version, engine build, and
Execution Profile version evolve independently.

## Portability smoke CI

The separate `linux-certified-quality` check runs the full locked quality gate
on every PR and push to `main`, with blocking manifest/fingerprint certification
and required exact goldens. The scheduled/RC Linux public-behavior job enforces
the same certification. See the [Linux gate and recertification
procedure](../../../docs/linux-certification.md) for its boundary and evidence.

The `Portability smoke` workflow runs on every pull request and push to `main`,
and can be dispatched manually. Its stable check names are
`portability-macos-arm64` and `portability-windows-x86_64`. The pinned runner
images are `macos-15` (arm64) and `windows-2025` (x86-64); each job asserts the
actual operating system, architecture, and byte order before testing. Both
install Python 3.14.5 and use `uv sync --locked` with uv 0.11.23.

The bounded selection runs public import/help checks, all small normative
cases through core and the Click adapter, and the installed console script.
The console script publishes both artifacts twice for the two format baselines,
an endpoint FAIL, and a CRS FAIL with `not_evaluated` Rule Outcomes. Each
execution's JSON must equal the local public core serialization. Corpus
comparison checks complete ordered Findings and Rule Outcomes and logical
GeoPackage schema, rows, CRS, geometry, and provenance. Whole JSON bytes are
compared with Linux goldens only on the certified compatibility fingerprint;
no cross-platform byte identity is claimed. Generated stress workloads and
full-suite platform-specific process/signal tests are outside these smoke jobs.

Each job uploads a JUnit report, observed `compatibility-manifest.json` files,
and generated JSON/GeoPackage artifacts from the pytest temporary directories,
including available evidence after a failure. The manifest assertions cover
Python, the operating system, architecture, byte order, and every native-stack
version reported by the engine. `.gitattributes` preserves LF source and
contract bytes on Windows while keeping Dataset Artifact inputs binary.

The workflow creates the parent report directory before pytest initializes
its temporary directory. Corpus text is decoded explicitly as UTF-8, including
supplemental Python sources, independently of the runner's locale.

All three checks must be configured as required in the `main` branch rules before
claiming required-check acceptance. Job failure is blocking in the workflow;
it does not by itself enforce merge protection. Require pull requests and apply
the protection to administrators when configuring these rules. Successful
macOS and Windows runs must be recorded separately from local Linux evidence.
