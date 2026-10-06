# Bounded isolation and determinism evidence

[Issue #49](https://github.com/d4mp3/geolint/issues/49) supplies supplemental
public-seam evidence for Phase 01 audit discrepancy D4. These probes run in
the normal compact pytest gate. They do not change the engine build, immutable
corpus inputs, certified manifest or reviewed goldens.

`tests/test_validation_isolation.py` establishes sequential references for
three distinct input/contract pairs: Shapefile ZIP PASS, invalid-geometry
GeoPackage FAIL with an eligible spatial peer, and CRS-mismatch GeoPackage
FAIL with unavailable prerequisites. Contract identities, Dataset Artifact bytes,
candidate ceilings, Finding ceilings and cancellation tokens differ per call.
The spatial candidate ceilings are exactly four and two for the spatial calls,
and one for the call whose endpoint Rule is not evaluated.

Each scenario repeats twice with three threads. Event gates at the real
pyogrio read boundary keep all calls alive with separate temporary directories;
a barrier at the real Shapely nearest-query boundary also overlaps the two
spatial evaluations. Public results and canonical bytes must equal each call's
own reference. This includes Findings, root references, eligibility effects,
canonical identifiers, provenance and acceptance at the exact candidate ceiling.
In the cancellation scenario the CRS-mismatch call raises the typed
`validation_cancelled` Technical Failure while its peers remain paused with
their directories intact. Those peers then complete normally. All observed
directories disappear after completion or failure. Findings artifacts for
each completed repeated result match their references through the independent
SQLite logical inspector.

`tests/test_environmental_determinism.py` tests these perturbations:

- Reverse and rotate actual native nearest-query matches and their aligned
  distances. A generated Dataset Artifact has two exact nearest ties, an excluded null
  target at index zero, and eligible targets at indices one and two. Every
  endpoint Finding chooses index one; all Finding identities/order, complete
  results, canonical bytes and logical artifacts remain equal. The exact
  six-candidate ceiling remains sufficient, and the diagnostic verifies that
  the native order actually changed.
- Use two Unicode temporary roots and opposite sibling-file creation orders
  around unchanged input snapshots. Reverse filesystem traversal at the public
  pathlib boundary and native GeoPackage layer discovery through pyogrio.
  Both supported formats retain complete results and bytes;
  temporary roots retain only their original sibling files after validation.
- Run the installed CLI for ZIP PASS and eligible-peer GeoPackage FAIL under
  Python hash seeds `0`, `1` and `8675309`, crossed with `LC_ALL=C` and
  `LC_ALL=en_US.UTF-8`. The twelve real executions vary current directories,
  input paths, temporary roots and sibling creation order. Each manifest must
  match its public-core reference before comparing exact canonical bytes.
  Every execution also writes a logically equal Findings GeoPackage and leaves
  its dedicated temporary root empty. Equality of the complete provenance
  additionally excludes changed input/output paths and execution context.

Linux locale evidence is mandatory: each locale is explicitly activated in a
subprocess and absence fails with setup instructions. The Linux public-behavior
workflow provisions `en_US.UTF-8` using `sudo locale-gen en_US.UTF-8`; `C` is the
standard built-in locale. Local Linux quality runs need the same locale (on
Ubuntu, run that command once). The locale/hash-seed matrix is Linux-only;
existing macOS and Windows smoke evidence retains its separate scope.

The read/query/traversal diagnostics wrap dependency boundaries without replacing
core execution or introducing public hooks. Events and barriers define overlap;
timeouts only bound deadlocks or stuck subprocesses. There are no sleeps or
performance assertions. GeoPackage comparisons inspect logical schema, CRS,
ordered rows, values and geometry, never whole-file SQLite hashes.

This is reproducible evidence for selected small workloads and perturbations,
not exhaustive proof across all schedules, locales, filesystem implementations,
native-library behavior or thread safety. It does not claim hard interruption
of native work, cross-fingerprint byte identity, performance limits, or release
acceptance for the other unresolved audit discrepancies.
