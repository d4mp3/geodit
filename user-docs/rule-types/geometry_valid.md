# `geometry_valid`

Checks that every geometry of a Layer is valid in the OGC Simple Features
sense, as GEOS checks it: a self-intersecting polygon, or a polygon with a hole
outside its shell, is invalid.

## Parameters

| Parameter | Required | Value |
| --- | --- | --- |
| `layer` | yes | The Layer to check. |

## Prerequisites

A `geometry_valid` Rule requires the Layer from a `required_layers` Rule and a
`geometry_not_empty` Rule for the same Layer; it skips the features that Rule
reported. It provides valid geometry, which `coordinate_range`,
`within_boundary` and `endpoint_near_feature` Rules on the Layer require. Only
one `geometry_valid` Rule may check a given Layer.

## Example

```yaml title="geometry_valid.yml"
--8<-- "user-docs/examples/rule-types/geometry_valid.yml"
```

[Download `geometry_valid.yml`](../examples/rule-types/geometry_valid.yml).
Both lines of the sample Dataset are valid, so it gives a PASS.

## Findings

| Target | Emitted when | `details` |
| --- | --- | --- |
| feature: the feature | the feature's geometry is invalid | `layer`, `reason`: `invalid`, `geometry_type`, `has_z`, `has_m` |

`geometry_type` is the geometry's type, such as `Polygon`, and `has_z` and
`has_m` say whether it has Z or M values. The Rules that depend on valid
geometry still run but skip the reported feature.
