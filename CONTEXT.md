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

**Boundary**:
The spatial extent defined by a Validation Contract as the permitted area for a Delivery Package. It applies to the package as a whole; individual rules determine which features must lie within it.
_Avoid_: Project boundary, Validation Boundary

**Rule**:
A configured check in a Validation Contract, identified by a unique rule identifier and backed by one built-in rule type. Multiple Rules may share a type while using different configurations.
_Avoid_: Check, Validator, Finding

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
The immutable outcome of a successfully completed validation of one Delivery Package against one Validation Contract. It includes a Verdict and the Findings produced by the rules.
_Avoid_: Technical Failure

**Finding**:
A single observation emitted by one validation rule about a specific feature, layer, field, or the Delivery Package as a whole. A Finding has a severity and actionable diagnostic information, but is not necessarily a failure.
_Avoid_: Error, Technical Failure

**Verdict**:
The binary compliance conclusion in a Validation Result: PASS or FAIL. It is derived deterministically from the Findings according to the Validation Contract and does not describe execution status.
_Avoid_: Status, Technical Failure

**Technical Failure**:
An inability to complete validation because the Delivery Package cannot be processed or the validation mechanism fails. It produces neither a Validation Result nor a Verdict and does not mean that the package failed its Validation Contract.
_Avoid_: FAIL, Finding, Validation Result
