# ADR 0002: Validation Results are invariant to how Rules are executed

Status: accepted

The same input, Validation Contract and compatible engine build must produce
byte-identical canonical Validation Result JSON regardless of which execution
mechanism (Python/Shapely, DuckDB, PostGIS or a later native backend) evaluated
each Rule. Which backend ran a Rule, timings and resource metrics belong to the
non-deterministic Run Record, never to the Validation Result or its Result
Provenance.

We chose this over the project-source vision (§15, §61), which put "backend
used" and execution metrics into the report, because the certified conformance
corpus and Result Provenance depend on byte-exact results. A faster backend
therefore cannot ship until it reproduces the reference results; a semantic
divergence between geometry libraries is a defect to fix or a documented
contract-visible limitation, not a different result.

The byte guarantee applies to inputs with content identity, whose bytes are
hashed while they are read. A live input such as a database table has no content
identity: its Result Provenance describes the source and marks the result as not
reproducible or comparable by content, while still being invariant to the
execution mechanism within that Validation Run.
