# Phase 01 conformance corpus v1

`cases.json` is the normative compact core and CLI matrix. Each case has a stable
identity, purpose, coverage obligations, exact SHA-256 identities for its
Delivery Package and Validation Contract bytes, applicable surfaces, and one
expected outcome family. Completed results reference byte-exact canonical JSON
and a logical Findings GeoPackage manifest. Failures reference a bounded
structured CLI diagnostic. `adapter_matrix.json` covers transport, command
alias, output destinations, status, and the eight exit codes without repeating
every Rule case across every CLI option.

The accepted `geolint-phase01-reference` Validation Contract uses generic
`lines` and `points` layers and a non-rectangular EPSG:2180 WKT Boundary. It
declares all eleven built-in Rules. The two
baseline packages contain semantically equivalent features in GeoPackage and
Shapefile ZIP form. Focused variants change one fact at a time; contract
variants are derived from the reference. All committed inputs are immutable
test data. The generators have `--check` modes and are never run as test setup.
The package generator pins the reviewed SQLite producer-version header and DBF
update date so local SQLite patch versions and the current day cannot change
input identities. These metadata adjustments preserve source attributes and
geometry and reproduce the committed bytes without regenerating goldens.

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
Generated contract, package, spatial, and Resource Budget cases use
`conformance_surfaces.py` to exercise the same inputs through the public core
and CLI, comparing canonical results or typed failure families. Engine-fault
cases inject failures at the native reader boundary while keeping the core and
CLI real; process-control exceptions remain outside the engine error wrapper.
The package target kind is accepted by the Findings GeoPackage schema; no
Phase 01 built-in Rule currently emits a package-level Finding. The corpus
therefore exercises layer, field, and feature Findings through core and CLI,
and checks package target support at the artifact schema boundary.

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
