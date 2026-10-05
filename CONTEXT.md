# GeoLint Validation

GeoLint determines whether a spatial Dataset, wherever it is stored, conforms to a declarative Validation Contract. Delivery acceptance is a separate web product built on this engine.

## Language

### Data under validation

**Dataset**:
The logical collection of Layers validated as a whole against one Validation Contract, whether it comes from a file, a database or a network location.
_Avoid_: Data source, Delivery

**Layer**:
A named collection of features sharing one schema within a Dataset.
_Avoid_: Table, Feature class

**Dataset Artifact**:
A Dataset read as one immutable byte sequence, such as a GeoPackage file or a ZIP archive containing Shapefiles. Its content identity is the checksum of those bytes. Classification depends on how the engine reads the Dataset, not on its format: the engine validates exactly the bytes it hashed. Result documents say Dataset Artifact from result schema version 2; the Python interface and the CLI still call it `delivery_package`.
_Avoid_: Delivery Package, Delivery, Dataset file

**Live Dataset**:
A Dataset read from a system that can change during or after validation, such as a database table. It has no content identity, so its Validation Result cannot be reproduced or compared by content.
_Avoid_: Snapshot, Table

**Boundary**:
The spatial extent defined by a Validation Contract as the permitted area for a Dataset. It applies to the Dataset as a whole; individual rules determine which features must lie within it.
_Avoid_: Project boundary, Validation Boundary

### Contracts and rules

**Validation Contract**:
An immutable, versioned definition of the data-quality rules and parameters used to validate a Dataset.
_Avoid_: Published contract, contract record

**Contract Validation Failure**:
An inability to load one complete Validation Contract because its source document is structurally or semantically invalid. Validation does not start, and no Validation Result or Verdict is produced.
_Avoid_: Finding, Technical Failure

**Rule**:
A configured check in a Validation Contract, identified by a unique rule identifier and backed by one built-in rule type. Multiple Rules may share a type while using different configurations.
_Avoid_: Check, Validator, Finding

**Rule Type**:
A built-in kind of Rule that defines the configuration a Rule may declare, the data it requires, and the Findings it can emit. The engine build fixes the set of Rule Types, and a Validation Contract can only reference these.
_Avoid_: Check type, Validator, Rule kind

### Running a validation

**Local Validation**:
A validation performed outside the formal delivery-acceptance workflow using an explicitly supplied Validation Contract. It has no acceptance authority.
_Avoid_: Formal validation

**Validation Run**:
One attempt to validate a Dataset against a Validation Contract. It ends in either a Validation Result or a Technical Failure.
_Avoid_: Job, Execution

**Execution Profile**:
The execution tuning applied to a Validation Run: its resource limits and the deadline it must meet. It decides only whether a run completes or ends in a Technical Failure, never what a Validation Result says, and it belongs to whoever runs the validation, never to the Validation Contract.
_Avoid_: Execution hints, Run configuration

**Run Record**:
The non-deterministic account of one Validation Run: time, host, which mechanism evaluated each Rule, durations, resource use and budgets. It never influences the Verdict.
_Avoid_: Result Provenance, Validation Result, Report

**Technical Failure**:
An inability to complete validation because the Dataset cannot be read or is rejected before Rules can run, the validation mechanism fails, or validation is interrupted. It produces neither a Validation Result nor a Verdict and does not mean that the Dataset failed its Validation Contract.
_Avoid_: FAIL, Finding, Validation Result, Validation failure, Engine failure

### Results

**Validation Result**:
The immutable outcome of a successfully completed validation of one Dataset against one Validation Contract. It includes a Verdict, one Rule Outcome for every declared Rule, and the Findings produced by completed Rules.
_Avoid_: Technical Failure, per-Rule result

**Rule Outcome**:
The account within a Validation Result of whether one Rule completed or was not evaluated because a discovered contract violation made its prerequisite data unavailable. It never represents a Technical Failure.
_Avoid_: Rule Result, Rule Status

**Finding**:
One atomic observation emitted by one validation rule about exactly one feature, Layer, field, or the Dataset as a whole. Its severity is either non-blocking (`info`, `warning`) or blocking (`error`, `critical`), and it carries actionable diagnostic information; aggregates belong to the Validation Result summary.
_Avoid_: Error, Diagnostic, Technical Failure

**Verdict**:
The binary compliance conclusion in a Validation Result: PASS when there are no blocking Findings, otherwise FAIL. It does not describe execution status.
_Avoid_: Status, Technical Failure

**Result Provenance**:
The deterministic evidence carried by a Validation Result that identifies the exact Dataset Artifact bytes (or, for a Live Dataset, describes its source and marks the result as not reproducible), Validation Contract bytes and identity, and compatible engine build that produced it. It excludes run-specific audit context such as the Delivery, project, actor, time, host, paths, and resource budgets, and it does not attest that an input is authentic.
_Avoid_: Run metadata, Audit record

## Delivery acceptance (separate web product, not built here)

These terms belong to the future web product and move to its repository when it is created.

**Delivery**:
A distinct submission in the formal delivery-acceptance workflow. Each submission is a new Delivery, even when it contains the same bytes as an earlier submission.
_Avoid_: Dataset Artifact

**Contract Draft**:
A mutable candidate definition being prepared for possible publication. It is not authorized for Formal Validation.
_Avoid_: Validation Contract, Contract Publication, Ruleset

**Contract Publication**:
A controlled authorization of exactly one Validation Contract version for use in Formal Validation. It is either published or archived, and projects are assigned to the publication rather than directly to the Validation Contract.
_Avoid_: Validation Contract

**Formal Validation**:
A validation of a Delivery performed within the delivery-acceptance workflow using the active Contract Publication assigned to the project. Unlike Local Validation, its result has acceptance authority.
_Avoid_: Local validation
