# `within_boundary`

Checks that the contract's [Boundary](../writing-contracts/index.md#boundary)
covers the whole geometry of every feature of a Layer. A feature that touches
the Boundary from inside is within it.

## Parameters

| Parameter | Required | Value |
| --- | --- | --- |
| `layer` | yes | The Layer to check. |

The contract must declare a `boundary`.

## Prerequisites

A `within_boundary` Rule requires the Layer from a `required_layers` Rule and a
`crs_matches`, a `geometry_not_empty` and a `geometry_valid` Rule for the same
Layer; it skips the features those Rules reported. When the contract also has a
blocking `coordinate_range` Rule for the Layer, it skips the features that Rule
reported too. It provides nothing other Rules require. Only one
`within_boundary` Rule may check a given Layer.

## Example

```yaml title="within_boundary.yml"
--8<-- "user-docs/examples/rule-types/within_boundary.yml"
```

[Download `within_boundary.yml`](../examples/rule-types/within_boundary.yml).
The Boundary is a triangle whose base is the first line of the sample Dataset,
so that line is covered, and the second line lies outside it. It gives a FAIL
with one Finding:

```json
--8<-- "user-docs/examples/rule-types/within_boundary.finding.json"
```

[Writing contracts](../writing-contracts/index.md#boundary) shows a contract
where `coordinate_range` passes and `within_boundary` fails.

## Findings

| Target | Emitted when | `details` |
| --- | --- | --- |
| feature: the feature | part of the feature's geometry lies outside the Boundary | `layer`, `reason`: `outside_boundary` |

The Finding's `diagnostic_geometry` is a point on the part of the geometry
outside the Boundary, or `null` when no such point can be derived.
