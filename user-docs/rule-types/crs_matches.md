# `crs_matches`

Checks that a Layer uses the contract's
[expected CRS](../writing-contracts/index.md#expected-crs). GeoLint does not
reproject, so data in any other CRS does not conform.

## Parameters

| Parameter | Required | Value |
| --- | --- | --- |
| `layer` | yes | The Layer to check against `expected_crs`. |

Two CRS definitions match when they describe the same CRS; a difference in axis
order alone does not count.

## Prerequisites

A `crs_matches` Rule requires the Layer from a `required_layers` Rule and a
`crs_present` Rule for the same Layer. It provides the match, which
`coordinate_range`, `within_boundary` and `endpoint_near_feature` Rules on the
Layer require. Only one `crs_matches` Rule may check a given Layer.

## Example

```yaml title="crs_matches.yml"
--8<-- "user-docs/examples/rule-types/crs_matches.yml"
```

[Download `crs_matches.yml`](../examples/rule-types/crs_matches.yml). This
contract expects EPSG:2177, but the sample Dataset is in EPSG:2180, so it gives
a FAIL with one Finding:

```json
--8<-- "user-docs/examples/rule-types/crs_matches.finding.json"
```

## Findings

| Target | Emitted when | `details` |
| --- | --- | --- |
| layer: the checked Layer | the Layer's CRS is not the expected CRS | `layer`, `actual_crs`, `expected_crs` |

`actual_crs` is the Layer's CRS as `AUTHORITY:code`, such as `EPSG:2180`. A CRS
without an authority code is shown as `custom:sha256:` followed by a checksum of
its definition, so two Layers with the same custom CRS show the same value.

After this Finding, every Rule that depends on the match for the Layer is not
evaluated.
