# Certified Linux quality gate

Every pull request and push to `main` runs the stable required check
`linux-certified-quality` in `.github/workflows/linux-quality.yaml`. Require it
alongside `portability-macos-arm64` and `portability-windows-x86_64` in `main`
branch protection, with pull requests required and administrator enforcement
enabled. The scheduled and release-candidate `public-behavior` job in
`stress-calibration.yaml` uses the same blocking certification and full quality
gate. Large generated ceilings stay in the scheduled/release-candidate tier;
timing, RSS and descriptive stress drift remain informational.

## Certification boundary

The reviewed certification is `tests/corpus/json_v1/manifest.json`; the
normative corpus also pins its fingerprint in `tests/conformance/v1/cases.json`.
The `v1` in those paths is the corpus version: the goldens hold result schema
version 2, Findings GeoPackage artifact schema version 2 and CLI error schema
version 2, certified deliberately in
[#89](https://github.com/d4mp3/geodit/issues/89) and
[#90](https://github.com/d4mp3/geodit/issues/90).
The supported byte-exact boundary is Linux x86-64, little-endian, CPython
3.14.5, the exact engine source build, and the locked native stack:
NumPy 2.5.5, pyogrio 0.13.0 / GDAL 3.12.4, Shapely 2.2.0 / GEOS 3.14.1,
and pyproj 3.8.0 / PROJ 9.8.1. Python patch version, native versions, engine
version and source-content hash all participate in certification. Runner image
labels alone are insufficient evidence.

Both Linux jobs pin uv 0.11.23, explicitly select managed Python 3.14.5 and
install with `uv sync --locked`. `UV_LOCKED=true` also prevents the quality
hooks' nested uv commands from updating the lock. The certification command
validates committed input bytes through the public core and compares its
observed manifest and fingerprint with both reviewed corpus identities:

```sh
uv run --locked python tests/check_linux_certification.py
```

Any mismatch blocks the job before golden evidence is accepted. The command
writes `reports/linux-certification.json` with status, diagnostics, expected
and observed values, including available evidence when certification fails.
The diagnostic points to that report and the recertification procedure.
`--certification` and `--conformance` allow isolated copies for deliberate
negative probes; CI always uses the committed defaults. The command never
edits the source certification, input bytes or goldens, except through the
explicit local drift recertification modes below.

The full `pre-commit run --all-files` gate runs Ruff, strict Mypy and the complete
compact pytest suite, including normative public-core/CLI conformance,
installed CLI executions, package/contract generator reproduction and exact
canonical JSON goldens. Linux jobs set pytest's `--require-linux-certification`
option so golden tests cannot fall back to semantic comparisons even if the
standalone checker is bypassed. JUnit is written to `reports/compact.xml`.
Both jobs upload all available reports on success or failure for 30 days;
setup/certification failures may precede creation of JUnit.

macOS and Windows retain semantic conformance and repeatability within each
observed environment. They do not enable the certification option and are not
required to produce Linux golden bytes. Findings GeoPackages are compared
logically, never by whole-file SQLite identity.

## Deliberate recertification

1. Investigate unexpected drift first. Restore the reviewed Python, lock,
   native wheels or source build when the change was unintended. Do not alter
   certification just to clear a failed check.
2. For an intentional engine/native change, capture the failed certification
   report and explain the changed compatibility fields and behavior in the PR.
   Review Rule semantics, ordered Findings and Rule Outcomes, canonical JSON
   values, and logical Findings GeoPackage artifacts against the specification.
3. Explicitly review and update both certified fingerprint declarations, the
   canonical corpus's certified manifest, affected JSON goldens/result hashes
   and logical artifact expectations. Inspect every output diff. Preserve
   immutable Dataset Artifact and Validation Contract identities unless their
   own deliberate change is approved. Use the corpus README procedures for
   input changes; package producer compatibility has a separate pinned recipe.
4. Select the newly reviewed Python/native environment in both Linux workflows
   if needed, and update this boundary documentation. Run the certification
   command, focused corpus tests and full commit quality gate. Retain a passing
   PR check and observed certification/JUnit artifacts before accepting the new
   boundary. Scheduled/RC evidence remains required for release acceptance.

No workflow regenerates goldens, replaces reviewed inputs, rewrites a certified
manifest or treats a changed fingerprint's semantic success as recertification.

## Build-identity-only recertification

The engine build content hash covers every file in `geodit_core`, so any edit
there, even a comment, changes three engine build identity fields: the
certified manifest's engine build content hash, the Result Provenance engine
build hash and the compatibility fingerprint. Strict certification then fails
although no behaviour changed. Use this procedure only for a `geodit_core`
change that is meant to keep every Verdict, Finding, Rule Outcome, Technical
Failure and artifact identical, such as a refactor. It never replaces
deliberate recertification: any intended output, Python or platform change
follows the procedure above, a new Geodit version follows
[engine-version-only recertification](#engine-version-only-recertification),
and a new native stack version follows
[native-stack-only recertification](#native-stack-only-recertification).

1. On the certified Linux stack, prove the drift:

   ```sh
   uv run --locked python tests/check_linux_certification.py --engine-build-drift
   ```

   The proof validates every certified case again through the public core and
   the Click CLI, and compares the current output with every golden: the
   manifests' recorded Verdicts, Finding, Rule Outcome and failure summaries
   and exit codes, canonical JSON in
   `tests/corpus/json_v1/` and `tests/conformance/v1/expected-json/`, the
   certified manifest and both certified fingerprints, the logical Findings
   GeoPackage manifests (`tests/corpus/gpkg_v2.json` and
   `tests/conformance/v1/expected-findings/`) and the CLI error documents in
   `tests/conformance/v1/expected-errors/`. It passes only when nothing differs
   except the three build identity fields and the recorded result hashes
   computed from them. For each canonical golden, putting the new identity into
   the golden bytes must reproduce the current output byte for byte. Every
   Dataset Artifact and Validation Contract must still match its recorded
   hash, and the rest of the compatibility manifest must match the reviewed
   one. Any other difference fails and is reported with its file and JSON
   path.
2. Recertify with the explicit write flag:

   ```sh
   uv run --locked python tests/check_linux_certification.py --engine-build-drift --write
   ```

   It repeats the proof. If the proof passes, it rewrites only those fields
   and the result hashes computed from them, keeping each file's formatting.
   It stages every file before replacing any, and it refuses to write when a
   golden changed after it was proven. If anything else differs, it exits 1
   and changes no file.
3. Attach `reports/engine-build-drift.json` to the pull request. It lists the
   certified and observed identities and every rewritten field with its old
   and new value. Review that only identity fields changed in the golden diff.
   Then run the standard certification command and the commit quality gate.

## Engine-version-only recertification

A release raises the version in `src/geodit_core/_version.py`. That version is
the certified manifest's `engine.version` and the Result Provenance
`engine_version`, and because the file belongs to `geodit_core` the edit also
changes the three engine build identity fields. Strict certification then
fails, and the build-identity proof rejects the new version. Use this procedure
in the pull request that raises the version, when it changes nothing else. A
release that also changes behaviour follows deliberate recertification above.

1. On the certified Linux stack, prove the drift:

   ```sh
   uv run --locked python tests/check_linux_certification.py --engine-version-drift
   ```

   The proof is the build-identity proof with two more fields it may rewrite:
   `engine.version` in the certified manifest and `engine_version` in every
   Result Provenance. A native stack change still fails it.
2. Recertify with `--engine-version-drift --write`, under the same guarantees
   as the build-identity write.
3. The command lists the files that still name the old version but are not part
   of the proof, such as the version output in
   `user-docs/getting-started/index.md` and the example result in
   `user-docs/understanding-results/index.md`. Update them by hand, together
   with the tests that assert the version.
4. Attach `reports/engine-version-drift.json` to the pull request, review that
   the golden diff changes only the version, build hashes, fingerprints and
   result hashes, and run the standard certification command and the commit
   quality gate.

## Native-stack-only recertification

A new NumPy, pyogrio/GDAL, Shapely/GEOS or pyproj/PROJ version changes the
certified manifest's `native_stack` and the compatibility fingerprint, so
strict certification fails. Dependabot proposes these versions in their own
`native-stack` group, whose pull request stays red until the new stack is
recertified. Use this procedure only when the new versions keep every Verdict,
Finding, Rule Outcome, Technical Failure and artifact identical. If an output
changes, follow deliberate recertification above or keep the old version.

1. Check out the pull request on the certified Linux stack, install its locked
   environment and prove the drift:

   ```sh
   uv sync --locked --python 3.14.5 --managed-python
   uv run --locked python tests/check_linux_certification.py --native-stack-drift
   ```

   The proof is the build-identity proof with a different set of fields it may
   rewrite: the seven `native_stack` versions and the compatibility
   fingerprint, plus the result hashes computed from them. Every golden must
   also still name the certified versions. The engine build identity must not
   change: a `geodit_core` change fails this proof, and a native stack change
   fails the build-identity and engine-version proofs, so recertify one kind of
   drift at a time. The drift flags cannot be combined.
2. Recertify with `--native-stack-drift --write`, under the same guarantees as
   the build-identity write.
3. The command lists the files that still name the old versions or fingerprint
   but are not part of the proof: this document's certification boundary, the
   example result in `user-docs/understanding-results/index.md` and the
   informational `tests/stress_reference.json`. Update them by hand.
4. Attach `reports/native-stack-drift.json` to the pull request, review that the
   golden diff changes only versions, fingerprints and result hashes, and run
   the standard certification command and the commit quality gate.

All drift modes are local-only: no workflow runs them, and strict certified
conformance stays on in CI for the recertified goldens.

## Regression evidence

`tests/test_linux_certification.py` invokes the actual certification command
against isolated copies with a changed GDAL manifest, canonical fingerprint,
or normative fingerprint. Every change must exit 1 with an actionable diagnostic
and retained observed evidence, leaving the reviewed source unchanged. A second
probe runs the real golden tests against a changed certified native manifest:
semantic mode passes, while required certification fails.
`tests/test_engine_build_drift.py` runs the build-identity-only mode with a
comment added to a copy of `geodit_core`. That build-identity drift must pass,
and `--write` must change only identity values and their result hashes. Changed
golden JSON, a changed logical Findings GeoPackage row, a changed certified
manifest, recorded summary, exit code, error document or input hash must fail,
report the field, and leave every file unchanged, including with `--write`.
`tests/test_native_stack_drift.py` runs the native-stack-only mode with Shapely
reporting a new version through `sitecustomize`, so every result stays the same
while the manifest changes. That drift must pass, and `--write` must change only
native versions, fingerprints and their result hashes. The same semantic drifts
must fail. Each mode must reject the other kind of drift, and the modes
cannot be combined.
`tests/test_engine_version_drift.py` runs the engine-version-only mode with a
new version written to a copy of `src/geodit_core/_version.py`. That drift must
pass, and `--write` must change only the version, build identity values and
their result hashes. The same semantic drifts and a native stack drift must
fail, and the build-identity mode must reject the new version.

## Verified PR and protection evidence

[PR #50](https://github.com/d4mp3/geodit/pull/50) ran candidate
`87ae8d08daed1906200b3d024bf9afa14c3c0f25` successfully:

| Required check | Execution and inspected artifacts |
| --- | --- |
| `linux-certified-quality` | [Run 36779184529](https://github.com/d4mp3/geodit/actions/runs/36779184529): certification and all quality hooks passed; JUnit has 412 tests, zero failures/errors/skips. [Artifact 11126757648](https://github.com/d4mp3/geodit/actions/runs/36779184529/artifacts/11126757648) contains JUnit and observed certification. |
| `portability-macos-arm64` | [Run 36779184478](https://github.com/d4mp3/geodit/actions/runs/36779184478): 42 tests, zero failures/errors/skips. [Artifact 11126189359](https://github.com/d4mp3/geodit/actions/runs/36779184478/artifacts/11126189359) includes observed Darwin arm64 manifests and repeated artifacts. |
| `portability-windows-x86_64` | Same [portability run](https://github.com/d4mp3/geodit/actions/runs/36779184478): 42 tests, zero failures/errors/skips. [Artifact 11127322169](https://github.com/d4mp3/geodit/actions/runs/36779184478/artifacts/11127322169) includes observed Windows AMD64 manifests and repeated artifacts. |

The downloaded Linux report's complete observed manifest equals the reviewed
manifest, and both corpus fingerprints equal
`ed2f4eab8d3888dcb04e2b6c2e5c8240ec1d03084602cce068d2a81b8d448570`.
The commit hook independently passed the same 412-test suite with required
certification, and separate standards/spec reviews each found zero findings.

Live GitHub API inspection verified that `main` requires all three named checks
from GitHub Actions (app ID 15368), requires pull requests and enforces the
protection for administrators. The existing non-strict up-to-date setting is
preserved. Hosted
artifacts expire after 30 days; the report, run identities and inspected JUnit
counts above remain in the repository. This PR evidence does not claim a new
scheduled/RC execution or complete Phase 01 release acceptance.
