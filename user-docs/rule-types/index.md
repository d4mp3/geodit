# Rule Types

A Rule Type is a built-in kind of Rule. It defines the `config` a Rule may
declare, the data the Rule requires and the Findings it can emit. The engine
build fixes the set of Rule Types; a Validation Contract can only use these
eleven.

| Rule Type | Checks that | Finding targets |
| --- | --- | --- |
| [`required_layers`](required_layers.md) | the listed Layers exist | layer |
| [`required_columns`](required_columns.md) | a Layer has the listed fields | field |
| [`field_types`](field_types.md) | a field has the expected logical type | field |
| [`unique_values`](unique_values.md) | a field has no duplicate values, and optionally no nulls | feature |
| [`crs_present`](crs_present.md) | a Layer has a usable CRS | layer |
| [`crs_matches`](crs_matches.md) | a Layer uses the expected CRS | layer |
| [`geometry_not_empty`](geometry_not_empty.md) | every feature has a non-empty geometry | layer, feature |
| [`geometry_valid`](geometry_valid.md) | every geometry is valid | feature |
| [`coordinate_range`](coordinate_range.md) | every vertex lies within the Boundary's bounding box | feature |
| [`within_boundary`](within_boundary.md) | the Boundary covers every geometry | feature |
| [`endpoint_near_feature`](endpoint_near_feature.md) | every line endpoint is near a feature of another Layer | feature |

Each page lists the Rule Type's `config` parameters, the Rules it requires and
provides, a minimal Validation Contract that uses it and the Findings it can
emit. [Writing contracts](../writing-contracts/index.md) covers the fields every
Rule shares and how [prerequisites](../writing-contracts/index.md#rules-build-on-each-other)
work.

## Every Rule Type

A few things hold for all of them:

- `config` accepts only the parameters listed on the Rule Type's page. An
  unknown or missing parameter is a Contract Validation Failure.
- Layer and field names are non-empty text and are matched exactly.
- Each Finding carries the `rule_id`, `severity` and `suggested_action` of the
  Rule that emitted it, a `message` and a `target`. The `details` mapping
  differs by Rule Type and is listed on each page.
- A Finding's `target` names what it is about: a `layer`, a `field` of a Layer,
  or a `feature` of a Layer, identified by its zero-based index within the
  Layer as `feature_ref`.
- Some Findings carry a `diagnostic_geometry`: a point in the expected CRS that
  locates the problem in the Findings GeoPackage. The others have `null`.

## The examples

Every example on these pages is a complete Validation Contract you can download
and run against the [sample
Dataset](../getting-started/index.md#download-the-sample-dataset). The sample
conforms to most of what a Rule Type can check, so where it can, an example
asks for something the sample lacks, and the page shows the first Finding it
emits. Each example includes only the Rules its Rule Type requires.
