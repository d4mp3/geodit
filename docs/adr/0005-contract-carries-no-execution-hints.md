# ADR 0005: Validation Contracts carry no execution hints

Status: accepted

A Validation Contract declares what a Dataset must satisfy, never how a Rule is
evaluated. It names no backend, engine, SQL dialect, batch size or pushdown
strategy. The engine chooses the execution mechanism from the Rule and the
Dataset's source, and per [ADR 0002](0002-backend-invariant-validation-result.md)
that choice cannot change the Validation Result.

Allowing hints would be the obvious escape hatch when a backend is slow or
diverges. We reject it because one contract must stay valid across GeoPackage,
GeoParquet, PostGIS and remote sources, and the contract bytes are part of
Result Provenance. Execution tuning belongs to the Execution Profile or engine
configuration, recorded in the Run Record.
