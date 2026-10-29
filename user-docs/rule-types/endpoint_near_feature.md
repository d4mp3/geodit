# `endpoint_near_feature`

Checks that every endpoint of every line in one Layer lies within a given
distance of a feature in another Layer, such as pipes ending at fittings or
road segments ending at junctions.

## Parameters

| Parameter | Required | Value |
| --- | --- | --- |
| `line_layer` | yes | The Layer whose line endpoints are checked. |
| `target_layer` | yes | The Layer whose features the endpoints must be near. Its features may be of any geometry type. |
| `max_distance_m` | yes | The greatest permitted distance in metres, a positive finite number. An endpoint exactly this far away is near. |

Distances are measured in the expected CRS, so the contract's `expected_crs`
must be a projected CRS whose two axes share one linear unit. A geographic CRS
such as `EPSG:4326` is a Contract Validation Failure.

The endpoints of a `LineString` are its first and last points. The parts of a
`MultiLineString` are first joined where they meet, and the ends of the
resulting chains are its endpoints. A closed line, or a
chain that closes into a ring, has no endpoints.

## Prerequisites

An `endpoint_near_feature` Rule requires both Layers from a `required_layers`
Rule, and a `crs_matches`, a `geometry_not_empty` and a `geometry_valid` Rule
for each of them. Features those Rules reported, in either Layer, are skipped:
such a line is not checked, and such a target is not a candidate. When the
contract also has a blocking `coordinate_range` Rule for either Layer, the
features it reported are skipped too. It provides nothing other Rules require.
Only one `endpoint_near_feature` Rule may check a given `line_layer` against a
given `target_layer`.

## Example

```yaml title="endpoint_near_feature.yml"
--8<-- "user-docs/examples/rule-types/endpoint_near_feature.yml"
```

[Download `endpoint_near_feature.yml`](../examples/rule-types/endpoint_near_feature.yml).
Every line endpoint of the sample Dataset is one metre from its nearest point,
more than the half metre this contract permits, so it gives a FAIL with four
Findings. The first is:

```json
--8<-- "user-docs/examples/rule-types/endpoint_near_feature.finding.json"
```

## Findings

| Target | Emitted when | `details` |
| --- | --- | --- |
| feature: the line | an endpoint is farther than `max_distance_m` from every candidate target | `endpoint`, `nearest_target_feature_ref`, `distance_m`, `max_distance_m` |
| feature: the line | the line has no endpoints, because it is closed or its parts join into rings | `reason`: `closed_line`, `nearest_target_feature_ref`: `null`, `distance_m`: `null`, `max_distance_m` |
| feature: the line | the feature is not a `LineString` or `MultiLineString` | `reason`: `nonlinear_geometry`, `nearest_target_feature_ref`: `null`, `distance_m`: `null`, `max_distance_m` |

One Finding is emitted for each endpoint that is too far, with the endpoint as
its `diagnostic_geometry`. The message numbers a line's endpoints in coordinate
order, by x and then y, not in drawing direction. `endpoint` gives the
endpoint's coordinates, `nearest_target_feature_ref` the nearest target feature
in `target_layer` as `{"index": n}`, like a target's `feature_ref`, and `distance_m` the distance to it. Both are
`null` when the target Layer has no candidate features.
