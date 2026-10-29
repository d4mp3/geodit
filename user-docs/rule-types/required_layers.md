# `required_layers`

Checks that the Dataset contains each listed Layer. Every other Rule Type reads
a Layer only once a `required_layers` Rule has established that it exists.

## Parameters

| Parameter | Required | Value |
| --- | --- | --- |
| `layers` | yes | A non-empty list of unique Layer names. |

## Prerequisites

A `required_layers` Rule requires no other Rule. It provides the presence of
each Layer it lists, which every other Rule reading that Layer requires. Each
Layer may be listed by only one `required_layers` Rule, but a contract may
split its Layers across several.

## Example

```yaml title="required_layers.yml"
--8<-- "user-docs/examples/rule-types/required_layers.yml"
```

[Download `required_layers.yml`](../examples/rule-types/required_layers.yml).
The sample Dataset has no `junctions` Layer, so it gives a FAIL with one
Finding:

```json
--8<-- "user-docs/examples/rule-types/required_layers.finding.json"
```

## Findings

| Target | Emitted when | `details` |
| --- | --- | --- |
| layer: the missing Layer | a listed Layer is not in the Dataset | `layer` |

One Finding is emitted for each missing Layer. Every Rule that reads a missing
Layer is not evaluated, so the absence is reported once.
