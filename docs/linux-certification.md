# Certified Linux quality gate

Every pull request and push to `main` runs the stable required check
`linux-certified-quality` in `.github/workflows/linux-quality.yml`. Require it
alongside `portability-macos-arm64` and `portability-windows-x86_64` in `main`
branch protection, with pull requests required and administrator enforcement
enabled. The scheduled and release-candidate `public-behavior` job in
`stress-calibration.yml` uses the same blocking certification and full quality
gate. Large generated ceilings stay in the scheduled/release-candidate tier;
timing, RSS and descriptive stress drift remain informational.

## Certification boundary

The reviewed certification is `tests/corpus/json_v1/manifest.json`; the
normative corpus also pins its fingerprint in `tests/conformance/v1/cases.json`.
The supported byte-exact boundary is Linux x86-64, little-endian, CPython
3.14.5, the exact engine source build, and the locked native stack:
NumPy 2.5.1, pyogrio 0.13.0 / GDAL 3.12.4, Shapely 2.1.2 / GEOS 3.13.1,
and pyproj 3.7.2 / PROJ 9.5.1. Python patch version, native versions, engine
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
edits the source certification, input bytes or goldens.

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
   immutable Delivery Package and Validation Contract identities unless their
   own deliberate change is approved. Use the corpus README procedures for
   input changes; package producer compatibility has a separate pinned recipe.
4. Select the newly reviewed Python/native environment in both Linux workflows
   if needed, and update this boundary documentation. Run the certification
   command, focused corpus tests and full commit quality gate. Retain a passing
   PR check and observed certification/JUnit artifacts before accepting the new
   boundary. Scheduled/RC evidence remains required for release acceptance.

No workflow regenerates goldens, replaces reviewed inputs, rewrites a certified
manifest or treats a changed fingerprint's semantic success as recertification.

## Regression evidence

`tests/test_linux_certification.py` invokes the actual certification command
against isolated copies with a changed GDAL manifest, canonical fingerprint,
or normative fingerprint. Every change must exit 1 with an actionable diagnostic
and retained observed evidence, leaving the reviewed source unchanged. A second
probe runs the real golden tests against a changed certified native manifest:
semantic mode passes, while required certification fails.

## Verified PR and protection evidence

[PR #50](https://github.com/d4mp3/geolint/pull/50) ran candidate
`87ae8d08daed1906200b3d024bf9afa14c3c0f25` successfully:

| Required check | Execution and inspected artifacts |
| --- | --- |
| `linux-certified-quality` | [Run 36779184529](https://github.com/d4mp3/geolint/actions/runs/36779184529): certification and all quality hooks passed; JUnit has 412 tests, zero failures/errors/skips. [Artifact 11126757648](https://github.com/d4mp3/geolint/actions/runs/36779184529/artifacts/11126757648) contains JUnit and observed certification. |
| `portability-macos-arm64` | [Run 36779184478](https://github.com/d4mp3/geolint/actions/runs/36779184478): 42 tests, zero failures/errors/skips. [Artifact 11126189359](https://github.com/d4mp3/geolint/actions/runs/36779184478/artifacts/11126189359) includes observed Darwin arm64 manifests and repeated artifacts. |
| `portability-windows-x86_64` | Same [portability run](https://github.com/d4mp3/geolint/actions/runs/36779184478): 42 tests, zero failures/errors/skips. [Artifact 11127322169](https://github.com/d4mp3/geolint/actions/runs/36779184478/artifacts/11127322169) includes observed Windows AMD64 manifests and repeated artifacts. |

The downloaded Linux report's complete observed manifest equals the reviewed
manifest, and both corpus fingerprints equal
`ed2f4eab8d3888dcb04e2b6c2e5c8240ec1d03084602cce068d2a81b8d448570`.
An exact copy is retained in
[the certification evidence](evidence/issue48-linux-certification.json).
The commit hook independently passed the same 412-test suite with required
certification, and separate standards/spec reviews each found zero findings.

Live GitHub API inspection verified that `main` requires all three named checks
from GitHub Actions (app ID 15368), requires pull requests and enforces the
protection for administrators. The existing non-strict up-to-date setting is
preserved. The inspected response fields and verification time are retained in
[the protection evidence](evidence/issue48-branch-protection.json). Hosted
artifacts expire after 30 days; the report, run identities and inspected JUnit
counts above remain in the repository. This PR evidence does not claim a new
scheduled/RC execution or complete Phase 01 release acceptance.
