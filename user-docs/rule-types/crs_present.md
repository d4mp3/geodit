# `crs_present`

Checks that a Layer has a coordinate reference system GeoLint can use. A
Shapefile without a `.prj` file, for example, has none.

## Parameters

| Parameter | Required | Value |
| --- | --- | --- |
| `layer` | yes | The Layer to check. |

## Prerequisites

A `crs_present` Rule requires the Layer from a `required_layers` Rule. It
provides the presence of the Layer's CRS, which a `crs_matches` Rule for that
Layer requires. Only one `crs_present` Rule may check a given Layer.

## Example

```yaml title="crs_present.yml"
--8<-- "user-docs/examples/rule-types/crs_present.yml"
```

[Download `crs_present.yml`](../examples/rule-types/crs_present.yml). The
`points` Layer of the sample Dataset has a CRS in both formats, so it gives a
PASS.

## Findings

| Target | Emitted when | `details` |
| --- | --- | --- |
| layer: the checked Layer | the Layer has no CRS, or no geometry column to have one | `layer`, `reason`: `missing` |
| layer: the checked Layer | the Layer declares a CRS that GeoLint cannot interpret | `layer`, `reason`: `unusable` |

After either Finding, the `crs_matches` Rule for the Layer, and every Rule that
depends on it, is not evaluated.
