# `geometry_not_empty`

Checks that a Layer has a geometry column and that every feature has a geometry
that is neither null nor empty.

## Parameters

| Parameter | Required | Value |
| --- | --- | --- |
| `layer` | yes | The Layer to check. |

## Prerequisites

A `geometry_not_empty` Rule requires the Layer from a `required_layers` Rule.
It provides usable geometry, which `geometry_valid`, `coordinate_range`,
`within_boundary` and `endpoint_near_feature` Rules on the Layer require. Only
one `geometry_not_empty` Rule may check a given Layer.

## Example

```yaml title="geometry_not_empty.yml"
--8<-- "user-docs/examples/rule-types/geometry_not_empty.yml"
```

[Download `geometry_not_empty.yml`](../examples/rule-types/geometry_not_empty.yml).
Both lines of the sample Dataset have a geometry, so it gives a PASS.

## Findings

| Target | Emitted when | `details` |
| --- | --- | --- |
| layer: the checked Layer | the Layer has no geometry column | `layer`, `reason`: `missing_geometry_column` |
| feature: the feature | the feature's geometry is null | `layer`, `reason`: `null` |
| feature: the feature | the feature's geometry is empty | `layer`, `reason`: `empty` |

After a Layer Finding, the Rules that depend on usable geometry for the Layer
are not evaluated. After a feature Finding, they still run but skip that
feature.
