# ADR 0003: This repository builds only the engine and CLI

Status: accepted

This repository contains the validation engine (`geolint_core`) and its CLI,
which validate any Dataset against a Validation Contract, and nothing built
around them: no user accounts, storage, review workflows or interface beyond the
CLI. Products built on GeoLint are independent projects in their own
repositories that depend on a versioned `geolint_core` or CLI release. Keeping
them out lets the engine release on its own cadence and enforces the rule that
the core imports no web, queue or database infrastructure.

Consequences: a consumer's domain never enters `CONTEXT.md`. Anything a consumer
needs from a Validation Run, such as content identity or provenance, has to be
exposed by the core's public API or the CLI's documented outputs rather than
reached into.
