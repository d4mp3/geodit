# Getting started

This page takes you from installing GeoLint to a first validation of a sample
Dataset, once with a PASS and once with a FAIL.

## Install GeoLint

GeoLint is installed as a command-line tool with
[uv](https://docs.astral.sh/uv/getting-started/installation/). Install uv
first; it provides Python 3.14 if your machine does not have it, so no other
Python setup is needed.

Install from the Git repository:

```bash
uv tool install git+https://github.com/d4mp3/geolint
```

The repository is private, so Git needs credentials with read access to it.

If you were given a built wheel instead, install it from the file:

```bash
uv tool install ./geolint-0.2.0-py3-none-any.whl
```

Check that the `geolint` command is on your path:

```console
$ geolint --version
geolint, version 0.2.0
```

## Download the sample Dataset

The guided example used throughout this documentation is a small synthetic
Dataset with two Layers in EPSG:2180:

- `lines`: two lines, from (0, 0) to (10, 0) and from (0, 10) to (10, 10),
  each with a text `line_id` (`A` and `B`);
- `points`: four points with a text `point_id`, each one metre from a line
  endpoint, at (0, 1), (10, 1), (0, 9) and (10, 9).

The same Dataset is available in both supported formats. Download either
Dataset Artifact, and the Validation Contract that describes it:

| File | What it is |
| --- | --- |
| [`lines-and-points.gpkg`](../examples/lines-and-points.gpkg) | The sample Dataset as a GeoPackage |
| [`lines-and-points.zip`](../examples/lines-and-points.zip) | The same Dataset as a ZIP of Shapefiles |
| [`lines-and-points.yml`](../examples/lines-and-points.yml) | The guided Validation Contract |
| [`lines-and-points-strict.yml`](../examples/lines-and-points-strict.yml) | A stricter variant of it, used below to produce a FAIL |

The guided Validation Contract requires both Layers, a unique text `line_id`,
the EPSG:2180 CRS, valid non-empty geometry, lines inside a Boundary, and every
line endpoint within one metre of a point. [Writing
contracts](../writing-contracts/index.md) walks through it Rule by Rule.

## Run a validation that passes

Validate the GeoPackage against the guided Validation Contract and write the
canonical JSON Validation Result to `pass.json`:

```console
$ geolint validate lines-and-points.gpkg --contract lines-and-points.yml --json pass.json
Validating Dataset Artifact…
Verdict: PASS
Findings: 0 total, 0 blocking, 0 non-blocking (critical 0, error 0, warning 0, info 0)
Validation Contract: lines-and-points@1.0.0
Canonical JSON: pass.json
Complete Findings: pass.json
$ echo $?
0
```

The Dataset conforms to the Validation Contract: every Rule completed and none
reported a Finding, so the Verdict is PASS and GeoLint exits with `0`.

The summary lines go to standard error and appear when it is a terminal. The
Validation Result itself is the JSON file; without `--json`, GeoLint writes it
to standard output.

## Run a validation that fails

The strict variant of the contract differs in one value: line endpoints must be
within half a metre of a point instead of one metre.

```diff
--- lines-and-points.yml
+++ lines-and-points-strict.yml
-contract_id: lines-and-points
+contract_id: lines-and-points-strict
   ...
   - rule_id: endpoints_near_points
     type: endpoint_near_feature
     severity: error
-    suggested_action: Move each line endpoint within one metre of a point.
+    suggested_action: Move each line endpoint within half a metre of a point.
     config:
       line_layer: lines
       target_layer: points
-      max_distance_m: 1
+      max_distance_m: 0.5
```

Validate the Shapefile ZIP this time, and also ask for a Findings GeoPackage:

```console
$ geolint validate lines-and-points.zip --contract lines-and-points-strict.yml --json fail.json --findings fail.gpkg
Validating Dataset Artifact…
Verdict: FAIL
Findings: 4 total, 4 blocking, 0 non-blocking (critical 0, error 4, warning 0, info 0)
Validation Contract: lines-and-points-strict@1.0.0
Canonical JSON: fail.json
Findings GeoPackage: fail.gpkg
F000001 [error] endpoints_near_points (kind=feature, layer=lines, feature_ref={'index': 0}): Endpoint 0 of feature 0 in layer 'lines' is not within 0.5 metres of an eligible feature in layer 'points'. Action: Move each line endpoint within half a metre of a point.
F000002 [error] endpoints_near_points (kind=feature, layer=lines, feature_ref={'index': 0}): Endpoint 1 of feature 0 in layer 'lines' is not within 0.5 metres of an eligible feature in layer 'points'. Action: Move each line endpoint within half a metre of a point.
F000003 [error] endpoints_near_points (kind=feature, layer=lines, feature_ref={'index': 1}): Endpoint 0 of feature 1 in layer 'lines' is not within 0.5 metres of an eligible feature in layer 'points'. Action: Move each line endpoint within half a metre of a point.
F000004 [error] endpoints_near_points (kind=feature, layer=lines, feature_ref={'index': 1}): Endpoint 1 of feature 1 in layer 'lines' is not within 0.5 metres of an eligible feature in layer 'points'. Action: Move each line endpoint within half a metre of a point.
Complete Findings: fail.json
$ echo $?
1
```

Every endpoint is one metre from its nearest point, so each of the four
endpoints breaks the half-metre requirement. Reading the output:

- **Verdict: FAIL** means at least one Finding is blocking. Severities `error`
  and `critical` block; `warning` and `info` do not.
- **Findings** counts them, split into blocking and non-blocking and by
  severity.
- Each Finding line gives its identifier (`F000001`), severity, the `rule_id`
  of the Rule that emitted it, and its target: here a feature of the `lines`
  Layer, identified by its zero-based index within the Layer. The message says
  what is wrong, and `Action` repeats the `suggested_action` declared for the
  Rule in the contract.
- The exit code is `1`, so a script or pipeline can tell a FAIL from a PASS
  without parsing the output.

The Findings GeoPackage `fail.gpkg` holds the same Findings as rows with a
point geometry at each offending endpoint; open it in QGIS next to the sample
Dataset to see where they are. [Understanding
results](../understanding-results/index.md) describes its columns, the
canonical JSON and every exit code.

A FAIL is a statement about the data: the Validation Run completed, and the Dataset does
not conform to the Validation Contract. When the Validation Contract cannot be
loaded, or the Dataset Artifact cannot be read, GeoLint produces no Verdict at
all and exits with a different code.

## Next steps

- [Writing contracts](../writing-contracts/index.md): encode your own
  requirements, starting from the guided Validation Contract.
- [Running validations](../running-validations/index.md): read a Dataset
  Artifact from standard input, replace existing outputs and control the
  status output.
