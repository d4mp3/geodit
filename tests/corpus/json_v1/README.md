# Canonical JSON corpus v1

These are reviewed, byte-exact result schema version 2 Validation Result JSON
examples for the Linux x86-64 engine fingerprint in `manifest.json`; `v1` is the
corpus version, which is independent of the result schema version. Each case uses the committed
`point.gpkg` bytes and its own Validation Contract. The manifest pins every
input hash, expected result hash, engine and native-stack manifest, and
compatibility fingerprint.

| Case | Expected result |
| --- | --- |
| `pass` | PASS with no Findings |
| `nonblocking` | PASS with one warning Finding for a missing Unicode-named layer |
| `fail` | FAIL with one error Finding for that layer |
| `not_evaluated` | FAIL with one root Finding and two transitive `not_evaluated` Rule Outcomes |

The `.json` files contain no BOM, insignificant whitespace, or trailing newline.
The test checks each case through the public core API and the real CLI. Runs
with the certified Python, native stack, platform, and engine release must
match the reviewed fingerprint and every byte of the goldens. Other stacks
still check core/CLI agreement and the case semantics.

PR and scheduled/RC Linux quality jobs enforce the reviewed manifest and both
corpus fingerprints before accepting golden evidence. They also require exact
comparison with `--require-linux-certification`. See the
[Linux gate and recertification procedure](../../../docs/linux-certification.md).

When an intentional output-affecting change updates the engine build identity,
review the changed result structure and values against the issue decisions,
inspect every JSON diff, and explicitly update the certified manifest and
goldens. Do not use blanket snapshot regeneration as acceptance evidence.
A `geolint_core` change that keeps behaviour changes only the build identity;
recertify it with the build-identity-only procedure in that document instead.
