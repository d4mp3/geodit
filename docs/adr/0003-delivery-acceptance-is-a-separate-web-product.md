# ADR 0003: Delivery acceptance is a separate web product

Status: accepted

This repository contains the validation engine (`geolint_core`) and its CLI,
which validate any Dataset against a Validation Contract. The delivery-acceptance
workflow, covering Deliveries, Contract Publication, Formal Validation, statuses,
reports, users and subscriptions, will be a separate web product in its own
repository that depends on `geolint_core` as a versioned library. It starts only
after the engine and CLI mature.

The project-source vision (§36) treats the web as part of one product. We keep
that intent, with no second validator and every Rule coming from the engine,
but split the repositories. The web has its own infrastructure, release cadence
and domain, and a repository boundary enforces the existing rule that the core
imports no web, queue or database infrastructure.

Consequences: the acceptance terms stay in `CONTEXT.md` under a separate heading
until the web repository exists. Anything the web needs from a Validation Run,
such as content identity or provenance, has to be exposed by the core's public
API rather than reached into.
