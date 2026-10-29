# `coordinate_range`

Checks that every vertex of every feature of a Layer lies within the bounding
box of the contract's [Boundary](../writing-contracts/index.md#boundary). It is
a fast, coarse test that catches coordinates far off, such as swapped axes or a
missing false easting.

## Parameters

| Parameter | Required | Value |
| --- | --- | --- |
| `layer` | yes | The Layer to check. |

The contract must declare a `boundary`. Its bounding box is used, including
its edges; for a `bbox` Boundary that is the box itself.

## Prerequisites

A `coordinate_range` Rule requires the Layer from a `required_layers` Rule and
a `crs_matches`, a `geometry_not_empty` and a `geometry_valid` Rule for the same
Layer; it skips the features those Rules reported. When it is blocking,
`within_boundary` and `endpoint_near_feature` Rules on the Layer skip the
features it reported, but they do not require it. Only one `coordinate_range`
Rule may check a given Layer.

## Example

```yaml title="coordinate_range.yml"
--8<-- "user-docs/examples/rule-types/coordinate_range.yml"
```

[Download `coordinate_range.yml`](../examples/rule-types/coordinate_range.yml).
The Boundary ends at y = 5, and the second line of the sample Dataset runs
along y = 10, so it gives a FAIL with one Finding:

```json
--8<-- "user-docs/examples/rule-types/coordinate_range.finding.json"
```

## Findings

| Target | Emitted when | `details` |
| --- | --- | --- |
| feature: the feature | a vertex of the feature lies outside the Boundary's bounding box | `layer`, `reason`: `out_of_range` |

One Finding is emitted per feature, however many of its vertices are outside.
Its `diagnostic_geometry` is the first such vertex, or `null` when that vertex
has a non-finite coordinate.
