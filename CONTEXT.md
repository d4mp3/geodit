# GeoLint Validation

GeoLint determines whether a completed spatial-data delivery conforms to an agreed quality standard before the delivery enters downstream systems.

## Language

**Validation Contract**:
An immutable, versioned definition of the data-quality rules and parameters used to validate a Delivery Package.
_Avoid_: Published contract, contract record

**Contract Publication**:
The controlled release of a Validation Contract version for use in Formal Validation, including its publication lifecycle and project assignment.
_Avoid_: Validation Contract

**Local Validation**:
A validation performed outside the formal delivery-acceptance workflow, using an explicitly supplied Validation Contract.
_Avoid_: Formal validation

**Formal Validation**:
A validation performed as part of the delivery-acceptance workflow using the Contract Publication assigned to the project.
_Avoid_: Local validation
