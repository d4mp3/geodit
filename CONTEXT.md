# GeoLint Validation

GeoLint determines whether a completed spatial-data delivery conforms to an agreed quality standard before the delivery enters downstream systems.

## Language

**Delivery**:
A distinct submission in the formal delivery-acceptance workflow. Each submission is a new Delivery, even when it contains the same bytes as an earlier submission.
_Avoid_: Delivery Package

**Delivery Package**:
The immutable spatial-data artifact submitted for validation: either one GeoPackage file or one ZIP archive containing Shapefiles. Its content identity is established by a checksum.
_Avoid_: Delivery

**Contract Draft**:
A mutable candidate definition being prepared for possible publication. It is not authorized for Formal Validation.
_Avoid_: Validation Contract, Contract Publication

**Validation Contract**:
An immutable, versioned definition of the data-quality rules and parameters used to validate a Delivery Package.
_Avoid_: Published contract, contract record

**Contract Validation Failure**:
An inability to load one complete Validation Contract because its source document is structurally or semantically invalid. Validation does not start, and no Validation Result or Verdict is produced.
_Avoid_: Finding, Technical Failure

**Boundary**:
The spatial extent defined by a Validation Contract as the permitted area for a Delivery Package. It applies to the package as a whole; individual rules determine which features must lie within it.
_Avoid_: Project boundary, Validation Boundary

**Rule**:
A configured check in a Validation Contract, identified by a unique rule identifier and backed by one built-in rule type. Multiple Rules may share a type while using different configurations.
_Avoid_: Check, Validator, Finding

**Rule Outcome**:
The account within a Validation Result of whether one Rule completed or was not evaluated because a discovered contract violation made its prerequisite data unavailable. It never represents a Technical Failure.
_Avoid_: Rule Result, Rule Status

**Contract Publication**:
A controlled authorization of exactly one Validation Contract version for use in Formal Validation. It is either published or archived, and projects are assigned to the publication rather than directly to the Validation Contract.
_Avoid_: Validation Contract

**Local Validation**:
A validation performed outside the formal delivery-acceptance workflow using an explicitly supplied Validation Contract. It has no acceptance authority.
_Avoid_: Formal validation

**Formal Validation**:
A validation of a Delivery performed within the delivery-acceptance workflow using the active Contract Publication assigned to the project. Unlike Local Validation, its result has acceptance authority.
_Avoid_: Local validation

**Validation Result**:
The immutable outcome of a successfully completed validation of one Delivery Package against one Validation Contract. It includes a Verdict, one Rule Outcome for every declared Rule, and the Findings produced by completed Rules.
_Avoid_: Technical Failure

**Result Provenance**:
The deterministic evidence carried by a Validation Result that identifies the exact Delivery Package bytes, Validation Contract bytes and identity, and compatible engine build that produced it. It excludes run-specific audit context such as the Delivery, project, actor, time, host, paths, and resource budgets, and it does not attest that an input is authentic.
_Avoid_: Run metadata, Audit record

**Finding**:
One atomic observation emitted by one validation rule about exactly one feature, layer, field, or Delivery Package as a whole. Its severity is either non-blocking (`info`, `warning`) or blocking (`error`, `critical`), and it carries actionable diagnostic information; aggregates belong to the Validation Result summary.
_Avoid_: Error, Technical Failure

**Verdict**:
The binary compliance conclusion in a Validation Result: PASS when there are no blocking Findings, otherwise FAIL. It does not describe execution status.
_Avoid_: Status, Technical Failure

**Technical Failure**:
An inability to complete validation because the Delivery Package is rejected before Rules can run, the validation mechanism fails, or validation is interrupted. It produces neither a Validation Result nor a Verdict and does not mean that the package failed its Validation Contract.
_Avoid_: FAIL, Finding, Validation Result
