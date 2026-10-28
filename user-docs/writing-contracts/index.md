# Writing contracts

A Validation Contract is a YAML document that states the data-quality
requirements a Dataset must meet. This page covers its anatomy, how Rules build
on each other, the expected CRS, the Boundary, and a realistic recipe: the
guided Validation Contract from [Getting started](../getting-started/index.md).

Every complete Validation Contract on this page is a file you can download and
run against the [sample Dataset](../getting-started/index.md#download-the-sample-dataset).

## Anatomy of a Validation Contract

```yaml title="minimal.yml"
--8<-- "user-docs/examples/minimal.yml"
```

[Download `minimal.yml`](../examples/minimal.yml). Against the sample Dataset
it gives a PASS.

The top-level fields are:

| Field | Required | Value |
| --- | --- | --- |
| `schema_version` | yes | Always `1`, the only Validation Contract schema version. |
| `contract_id` | yes | A lowercase slug: a letter, then letters, digits or hyphens. |
| `contract_version` | yes | A version in `major.minor.patch` form, such as `1.0.0`. |
| `expected_crs` | yes | The CRS the Dataset must use, as `EPSG:<code>`. See [Expected CRS](#expected-crs). |
| `boundary` | when a Rule uses it | The permitted area for the Dataset. See [Boundary](#boundary). |
| `rules` | yes | An ordered, non-empty list of up to 256 Rules. |

Each Rule has the same five fields:

| Field | Value |
| --- | --- |
| `rule_id` | An identifier in `lower_snake_case`, unique within the contract. Findings and Rule Outcomes refer to the Rule by it. |
| `type` | One of the built-in [Rule Types](../rule-types/index.md). |
| `severity` | `info`, `warning`, `error` or `critical`, given to every Finding the Rule emits. |
| `suggested_action` | Non-empty text telling the data provider how to fix a Finding. It is repeated with each Finding. |
| `config` | A mapping whose fields depend on the Rule Type. |

Several Rules may share a type with different configurations, as the two
`crs_present` Rules in the recipe below do.

Severity decides the Verdict. A Finding from an `error` or `critical` Rule is
blocking and makes the Verdict FAIL; a Finding from an `info` or `warning` Rule
is reported but leaves the Verdict PASS. In `minimal.yml`, a Dataset without a
`line_id` field would still pass, with one `warning` Finding, while a Dataset
without the `points` Layer would fail.

`contract_id`, `contract_version` and the checksum of the contract bytes are
recorded in every Validation Result, so give a changed contract a new version.

### When a contract is rejected

GeoLint checks the whole Validation Contract before it reads any data. Unknown
fields, missing fields, invalid values and unmet [prerequisites](#rules-build-on-each-other)
are a Contract Validation Failure: no Rule runs, no Verdict is produced, and
GeoLint exits with `3`.
[`missing-prerequisite.yml`](../examples/missing-prerequisite.yml) declares a
`crs_matches` Rule without the `crs_present` Rule it depends on:

```console
$ geolint validate lines-and-points.gpkg --contract missing-prerequisite.yml
Validation Contract is structurally or semantically invalid.
$ echo $?
3
```

Add `--error-format json` to see every problem with its location in the
document:

```console
$ geolint validate lines-and-points.gpkg --contract missing-prerequisite.yml --error-format json
{"cli_error_schema_version":2,"exit_code":3,"kind":"contract_validation_failure","code":"contract_validation_failed","message":"Validation Contract is structurally or semantically invalid.","suggested_action":"Correct the Validation Contract.","details":{"schema_version":1,"diagnostics":[{"code":"missing_prerequisite_provider","path":"$.rules[1]","message":"No Rule provides the crs_present prerequisite."}]}}
```

Each diagnostic has a `code`, a `path` into the document (`$.rules[1]` is the
second Rule) and a `message`. [Understanding
results](../understanding-results/index.md) lists every exit code and error
field.

## Rules build on each other

Most Rules can only check data that another Rule has already established. A
`crs_matches` Rule cannot compare a CRS that may be missing, so it relies on a
`crs_present` Rule for the same Layer. These prerequisites are part of the
contract: you declare the Rules that provide them, and GeoLint rejects a
contract where one is missing.

| A Rule of this type | Requires, for each Layer it reads |
| --- | --- |
| any type except `required_layers` | the Layer listed by a `required_layers` Rule |
| `field_types`, `unique_values` | the field listed by a `required_columns` Rule for that Layer |
| `crs_matches` | a `crs_present` Rule |
| `geometry_valid` | a `geometry_not_empty` Rule |
| `coordinate_range`, `within_boundary`, `endpoint_near_feature` | a `crs_matches`, a `geometry_not_empty` and a `geometry_valid` Rule |

`endpoint_near_feature` reads two Layers, so both need these Rules.

Each prerequisite in the table must be provided by exactly one Rule, and that
Rule must be blocking (`error` or `critical`): a Dataset that breaks a prerequisite has
already failed. The order of Rules in the document does not matter; GeoLint
runs each Rule after the ones it depends on.

When a prerequisite fails for a whole Layer, because the Layer or field is
missing or the CRS is missing or wrong, the Rules that depend on it are not
evaluated. Their Rule Outcome in the Validation Result is `not_evaluated` and
they emit no Findings, so one cause produces one Finding. When a prerequisite
fails for individual features, such as an empty or invalid geometry, the
dependent Rules skip only those features.

## Expected CRS

Every Validation Contract declares `expected_crs`, written as `EPSG:` followed
by the code, such as `EPSG:2180`. GeoLint does not reproject: data in another
CRS does not conform. Two Rule Types check it, one Rule per Layer:

- `crs_present` reports a Layer that has no CRS, for example a Shapefile
  without a `.prj` file, or a CRS GeoLint cannot use;
- `crs_matches` reports a Layer whose CRS is not the expected CRS. The Finding
  names the CRS the Layer actually uses.

```yaml title="crs.yml"
--8<-- "user-docs/examples/crs.yml"
```

[Download `crs.yml`](../examples/crs.yml). Both Layers of the sample Dataset
are in EPSG:2180, so it gives a PASS.

The expected CRS is also the CRS of the Boundary coordinates and of the
diagnostic points in the Findings GeoPackage. `endpoint_near_feature` measures
distances in metres, so a contract that uses it must expect a projected CRS
whose axes share one known linear unit; a geographic CRS such as `EPSG:4326` is
rejected.

## Boundary

A Boundary is the permitted area for the Dataset, declared once at the top
level with exactly one of two forms:

```yaml
boundary:
  bbox: [0, 0, 10, 10]  # minx, miny, maxx, maxy
```

```yaml
boundary:
  wkt: POLYGON ((0 0, 10 0, 10 10, 0 10, 0 0))
```

The WKT must be a valid two-dimensional `POLYGON` or `MULTIPOLYGON` with at
most 10,000 coordinates. Its coordinates are in the expected CRS.

The Boundary applies to the Dataset as a whole; Rules decide which features
must lie within it. Two Rule Types use it, and a contract that declares either
of them without a Boundary is rejected:

- `coordinate_range` checks that every vertex of every feature in the Layer
  lies within the Boundary's bounding box: a fast, coarse test.
- `within_boundary` checks that the Boundary covers each feature's whole
  geometry. A feature that touches the Boundary from inside is within it.

When the contract also declares a blocking `coordinate_range` Rule for a Layer,
`within_boundary` and `endpoint_near_feature` skip the features it has already
reported. This is optional: unlike the prerequisites above, they run without
it.

The two can disagree when the Boundary is not a rectangle. This contract uses a
triangular Boundary:

```yaml title="boundary.yml"
--8<-- "user-docs/examples/boundary.yml"
```

[Download `boundary.yml`](../examples/boundary.yml). Against the sample Dataset
it gives a FAIL with one Finding:

```console
$ geolint validate lines-and-points.gpkg --contract boundary.yml --json boundary.json
Validating Dataset Artifact…
Verdict: FAIL
Findings: 1 total, 1 blocking, 0 non-blocking (critical 0, error 1, warning 0, info 0)
Validation Contract: lines-and-points-boundary@1.0.0
Canonical JSON: boundary.json
F000001 [error] lines_within_boundary (kind=feature, layer=lines, feature_ref={'index': 1}): Feature 1 in layer 'lines' extends outside the Boundary. Action: Move lines inside the Boundary.
Complete Findings: boundary.json
```

Both lines have their vertices inside the triangle's bounding box, from (0, 0)
to (10, 10), so `lines_coordinate_range` passes. The first line runs along the
triangle's base and is covered by it; the second line, along y = 10, lies
outside the triangle except at its corner, so `lines_within_boundary` reports
it.

## A realistic recipe

The guided Validation Contract combines fifteen Rules with a Boundary. It
describes a Dataset of lines whose ends must connect to points, such as pipes
and their fittings or road segments and their junctions:

```yaml title="lines-and-points.yml"
--8<-- "user-docs/examples/lines-and-points.yml"
```

[Download `lines-and-points.yml`](../examples/lines-and-points.yml). Against the
sample Dataset it gives a PASS in either format.

Read from top to bottom, it asks for:

1. **Structure.** Both Layers must exist (`required_layers`), and `lines` must
   have a `line_id` field (`line_id_required`).
2. **Attributes.** `line_id` must be text (`line_id_type`) and unique, with
   null values reported too (`line_ids_unique`).
3. **CRS.** Both Layers must have a CRS, and it must be EPSG:2180.
4. **Geometry.** Every line and point must have a non-empty, valid geometry.
5. **Location.** Every line must lie within the Boundary, a square with a notch
   cut into its western edge. `lines_coordinate_range` catches lines far
   outside it before `lines_within_boundary` checks them against the exact
   shape.
6. **Connectivity.** Every line endpoint must be within one metre of a point
   (`endpoints_near_points`).

Every Rule is `error`, so any Finding fails the Dataset. Every prerequisite in
the table above is provided once, which is why the CRS and geometry Rules
appear for `points` even though no other Rule checks points directly:
`endpoints_near_points` reads them.

To adapt it, rename the Layers and fields, set your CRS and Boundary, and add
or remove Rules from the [Rule Types](../rule-types/index.md) catalogue. Make a
Rule `warning` instead of `error` when its Findings should be reported without
failing the Dataset, unless another Rule depends on it.
