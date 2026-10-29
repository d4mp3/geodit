# Concepts

GeoLint determines whether a spatial Dataset conforms to a declarative
Validation Contract. This page defines the terms the documentation, the
messages and the outputs use. Each term means exactly one thing, so a FAIL, a
Finding and a Technical Failure are never interchangeable.

## Data under validation

### Dataset

The logical collection of Layers validated as a whole against one Validation
Contract. GeoLint reads a Dataset from a Dataset Artifact.

### Layer

A named collection of features sharing one schema within a Dataset: a vector
layer of a GeoPackage, or one Shapefile in a ZIP of Shapefiles, named after its
file name without the extension.

### Dataset Artifact

A Dataset read as one immutable sequence of bytes: a GeoPackage file, or a ZIP
archive containing Shapefiles. Its identity is the SHA-256 checksum of those
bytes, and GeoLint validates exactly the bytes it hashed. GeoLint recognises
the format from the content, not the file name. See [Running
validations](../running-validations/index.md#inputs).

### Boundary

The spatial extent a Validation Contract defines as the permitted area for a
Dataset. It applies to the Dataset as a whole; individual Rules, such as
[`within_boundary`](../rule-types/within_boundary.md), decide which features
must lie within it. See [Writing contracts](../writing-contracts/index.md#boundary).

## Contracts and rules

### Validation Contract

An immutable, versioned definition of the data-quality Rules and parameters
used to validate a Dataset: a YAML document with a `contract_id`, a
`contract_version`, an expected CRS, an optional Boundary and its Rules. See
[Writing contracts](../writing-contracts/index.md).

### Contract Validation Failure

GeoLint could not load the Validation Contract because the document is
structurally or semantically invalid. Validation does not start, and there is
no Validation Result or Verdict. Exit code `3`. See [When a contract is
rejected](../writing-contracts/index.md#when-a-contract-is-rejected).

### Rule

A configured check in a Validation Contract, identified by a unique `rule_id`
and backed by one built-in Rule Type. Several Rules may share a Rule Type with
different configurations, for example one `required_columns` Rule per Layer.

### Rule Type

A built-in kind of Rule, such as `crs_matches` or `geometry_valid`. It defines
the configuration a Rule may declare, the data it requires and the Findings it
can emit. The GeoLint version fixes the set of Rule Types; a Validation
Contract can only use these. See [Rule Types](../rule-types/index.md).

## Running a validation

### Validation Run

One attempt to validate a Dataset against a Validation Contract: one
`geolint validate` command. It ends in either a Validation Result or a
Technical Failure.

### Execution Profile

The resource limits and the deadline applied to a Validation Run. It decides
only whether a run completes or ends in a Technical Failure, never what a
Validation Result says. It belongs to whoever runs the validation, not to the
Validation Contract. See [Execution limits](../execution-limits/index.md).

### Technical Failure

GeoLint could not complete validation: the Dataset Artifact cannot be read or
is not a supported format, a limit or the deadline was exceeded, the engine
failed, or the run was interrupted. There is no Validation Result and no
Verdict. A Technical Failure does not mean the Dataset failed its Validation
Contract. Exit code `2`, `4` or `130`. See
[Troubleshooting](../troubleshooting/index.md).

## Results

### Validation Result

The immutable outcome of a completed validation of one Dataset against one
Validation Contract. It holds the Verdict, one Rule Outcome for every declared
Rule, the Findings, and the Result Provenance. GeoLint writes it as [canonical
JSON](../understanding-results/index.md#canonical-json) and, on request, as a
[Findings GeoPackage](../understanding-results/index.md#findings-geopackage).

### Rule Outcome

The record in a Validation Result of whether one Rule completed or was not
evaluated, because a blocking Finding made the data it needs unavailable. A
Rule that was not evaluated is not a Technical Failure. See [Rule
Outcomes](../understanding-results/index.md#rule-outcomes).

### Finding

One observation emitted by one Rule about exactly one feature, Layer, field or
the Dataset as a whole. Its severity is non-blocking (`info`, `warning`) or
blocking (`error`, `critical`), and it says what is wrong and what to do about
it. See [Findings](../understanding-results/index.md#findings).

### Verdict

The compliance conclusion of a Validation Result: PASS when there are no
blocking Findings, otherwise FAIL. Exit code `0` or `1`. It says nothing about
how the run went; a run that could not complete has no Verdict at all.

A PASS means only that the Dataset conforms to the Validation Contract you
supplied. It does not certify the data beyond the Rules that contract declares.

### Result Provenance

The evidence in a Validation Result of exactly what produced it: the checksums
of the Dataset Artifact and Validation Contract bytes, the contract's identity,
and the GeoLint build. It contains no time, host, user, paths or resource
limits, so the same Dataset Artifact and Validation Contract validated by the
same GeoLint build always give the same result, byte for byte. It identifies
the inputs; it does not attest that they are authentic. See [Provenance
fields](../understanding-results/index.md#provenance-fields).
