# ADR 0007: Rule Types are built in and declared declaratively; users compose, not program

Status: accepted

Each Rule Type is one module whose configuration is a declarative field
specification carrying explicit diagnostic codes and messages. That one
declaration drives contract parsing and Contract Validation Failure diagnostics,
`geolint rules list`, and later a schema from which the separate web product
renders Contract Draft forms and editors validate contract files. The set of
Rule Types is sealed by the engine build.

Users, in the CLI or the web GUI, compose Rules from these Rule Types and
configure them. They do not supply code or plugins: user code would make
behaviour no longer fixed by the engine build, breaking Result Provenance and
certified results ([ADR 0002](0002-backend-invariant-validation-result.md)).
When users need more expressiveness, we add a built-in Rule Type, for example
one evaluating a deterministic expression language whose expressions are
configuration and therefore part of the contract bytes.

We chose declarative specifications over hand-written per-type parsers because
parser code cannot be read by the web, which would then duplicate field
knowledge in a second place ([ADR 0003](0003-delivery-acceptance-is-a-separate-web-product.md)).
