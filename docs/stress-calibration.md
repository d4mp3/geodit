# Scheduled stress and calibration evidence

The `Stress and calibration` GitHub Actions workflow runs every Monday at
03:23 UTC, on tags matching `v*-rc*`, and on manual dispatch. It checks the
revision selected by the triggering event. For a release candidate, create
the RC tag on the intended commit and require **both jobs and every matrix
entry** to pass before promotion. A failed scheduled run requires investigation;
a green compact suite alone is not full ceiling evidence.

The workflow uses Ubuntu 24.04 x86-64, Python 3.14.5 and `uv sync --locked`.
The quality job runs the repository's pre-commit gate and retains JUnit evidence
for safeguards, candidate limits, budget/batching invariance, cooperative
deadline and cancellation paths. Deadline tests use a controlled clock around
real native reads; cancellation uses the public token and real CLI SIGINT.
They do not depend on a machine completing work within an arbitrary duration.

The full matrix runs every Resource Budget ceiling in an isolated process.
The compact harness test runs the same generators at small sizes in the normal
test suite. Each generated workload has an independently counted quantity equal
to the accepted ceiling. With ceilings `quantity + 1`, `quantity`, and
`quantity - 1`, it proves admission below and at the boundary and atomic
rejection immediately above it. Both the public package-root API and the actual
Click command execute each case. Failures must have the exact work-limit code,
CLI exit 2, and no partial stdout. Successful runs must preserve complete
Finding counts and byte-identical canonical JSON across sufficient budgets.

Full quantities are 150 MiB source bytes, 256 archive members, 600 MiB expansion,
32 layers, 128 fields, 500,000 features per layer, 1,000,000 total features,
250,000 coordinates per feature, 10,000,000 total coordinates, 1 MiB per text
value, 256 MiB total text, 100,000 Findings, 2,000,000 candidate pairs per Rule,
and 5,000,000 total pairs. Candidate cases use exact nearest-distance ties; the
total case accumulates across five distinct Rule selectors. SHP padding counts
toward archive expansion while retaining the declared spatial records.

Ceilings are isolated, not combined. For example, a GeoPackage holding 256 MiB
of text necessarily needs a source-byte override; reports include the actual
budget used. These workloads test the production engine, whereas the original
calibration prototype tested native operations and Finding-shaped values.
Their durations and RSS are not directly interchangeable benchmark scores.

Nine fixed Validation Contract safeguards have generated below/at/above cases:
source bytes, YAML nodes, depth, scalar bytes, mapping-key bytes, Rule count,
Boundary WKT coordinates, diagnostic text bytes, and identifier bytes.
Some parser-level probes are intentionally invalid at the semantic level;
their assertions distinguish the specific safeguard diagnostic from later
schema rejection. They execute through core and CLI and stay in the compact tier.

## Reports and drift

Every matrix artifact contains a versioned JSON report. Logical checks and
the immutable profile comparison, including the default CLI deadline, block
the job. The report reads the policy through the CLI's actual profile loader.
Native-stack drift, wall-clock
duration and Linux process peak RSS are **informational, with no SLA**.
Peak RSS includes generation, validation and CLI serialization in that worker;
duration includes generation and all three boundary probes. It is not a
validation-only performance measurement. The CI timeout is supervisor protection,
not a measured engine performance threshold. Artifacts are retained for 30 days,
including failure reports when a worker exits unsuccessfully or baseline
validation raises an engine error.

`tests/stress_reference.json` records the accepted profile and reference class
from [issue #17](https://github.com/d4mp3/geolint/issues/17#issuecomment-5804720209):
four logical CPUs, 8 GiB available memory target and local SSD. The original
prototype actually started with 5.63 GiB available memory. The complete native
manifest adds GEOS, PROJ and pyproj from the reviewed Linux conformance golden.
Reports carry the current truthful compatibility manifest, Python/platform/native
differences, CPU affinity, installed host memory and an explicit `unmeasured`
storage field. Installed RAM is not available RAM, and a hosted runner is not
assumed to match the reference class.

Review drift with the conformance evidence before accepting a new stack.
Neither drift nor noisy timing rewrites a reference or regenerates goldens.
Any recalibration of the immutable profile requires a newly named profile;
`phase01-local-v1` is never changed in place. Logical budgets and cooperative
deadlines do not enforce hard RSS, CPU or native-call containment.

## Local reproduction

```sh
uv sync --locked
uv run python tests/stress_runner.py --tier compact --output /tmp/compact.json
uv run python tests/stress_runner.py --tier full --output /tmp/full.json
uv run python tests/stress_runner.py --tier full --case max_total_spatial_candidate_pairs --output /tmp/pairs.json
uv run pytest tests/test_generated_contract_safeguards.py tests/test_execution_control.py tests/test_endpoint_near_feature.py
```

The full runner starts a fresh worker per ceiling and returns nonzero if any
logical assertion, child process, or immutable-profile check fails. It generates
large inputs only in temporary directories and removes them after each worker.
Run it on an otherwise quiet Linux host with enough memory and temporary disk
for the selected case. The default test suite uses only compact sizes.
