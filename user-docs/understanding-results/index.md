# Understanding results

This page explains what a Validation Run produces: the Verdict and its
Findings, the canonical JSON Validation Result, the Findings GeoPackage, the
exit code, and the error diagnostic GeoLint prints when a run produces no
Verdict. It describes [the schema versions](#schema-versions) shipped with
GeoLint 0.2.0.

## How a run ends

A Validation Run ends in one of three ways, and only the first is a statement
about the data:

| Outcome | What it means | Verdict | Exit code |
| --- | --- | --- | --- |
| Validation Result | Every declared Rule completed or was not evaluated, as its [Rule Outcome](#rule-outcomes) records. | PASS or FAIL | `0` or `1` |
| Contract Validation Failure | The Validation Contract could not be read or is invalid. No Rule ran. | none | `3` |
| Technical Failure | The Dataset Artifact could not be read, is not a supported format, or validation could not complete. | none | `2`, `4` or `130` |

A FAIL means the run worked and the Dataset does not conform to the Validation
Contract: fix the data. A Contract Validation Failure means the contract is at
fault: fix the contract. A Technical Failure says nothing about whether the
Dataset conforms: fix the input, raise a [limit](../execution-limits/index.md)
or rerun. Neither failure writes canonical JSON or a Findings GeoPackage.

GeoLint can also stop before a Validation Run starts, without a Verdict: on a
usage error, such as a missing `--contract` or an invalid limit (exit code
`64`), or on a refused [output
destination](../running-validations/index.md#output-destinations) (exit code
`5`).

A PASS means only that the Dataset conforms to the Validation Contract you
supplied. It does not certify the data beyond the Rules that contract declares.

## Verdict

The Verdict is FAIL when at least one Finding is blocking, and PASS otherwise.
A Finding's severity is the `severity` of the Rule that emitted it:

| Severity | Blocking |
| --- | --- |
| `info` | no |
| `warning` | no |
| `error` | yes |
| `critical` | yes |

A PASS can therefore carry `info` and `warning` Findings.

## Findings

A Finding is one observation about exactly one thing in the Dataset, its
target. The target's `kind` says what that is:

| Target kind | The Finding is about | Target fields |
| --- | --- | --- |
| `dataset` | the Dataset as a whole | none |
| `layer` | one Layer | `layer` |
| `field` | one field of a Layer | `layer`, `field` |
| `feature` | one feature of a Layer | `layer`, `feature_ref` |

`feature_ref` identifies the feature by its zero-based `index` within the
Layer, in the order the Dataset Artifact stores the features. The Rule Type
pages list which target kinds and `details` each [Rule Type](../rule-types/index.md)
emits.

Findings are numbered `F000001`, `F000002` and so on, in the order the Rules
are declared in the Validation Contract. The numbering is part of the result:
the same Dataset Artifact and Validation Contract always give the same
identifiers.

## Rule Outcomes

The result has one Rule Outcome for every Rule the Validation Contract
declares, in declaration order. Its `status` is:

- `completed`: the Rule ran. Its `finding_count` may be zero or more.
- `not_evaluated`: the Rule could not run because a blocking Finding made its
  prerequisite data unavailable, for example a `crs_present` Rule for a Layer
  that a `required_layers` Rule found missing. `root_blocking_finding_ids`
  names those Findings.

A Rule that is not evaluated is not a Technical Failure. The run completed,
and the blocking Finding that caused it already makes the Verdict FAIL.
[`not-evaluated.yml`](../examples/not-evaluated.yml) requires a `junctions`
Layer the sample Dataset does not have, and checks its CRS. The second Rule
Outcome of its result is:

```json
{"finding_count":0,"root_blocking_finding_ids":["F000001"],"rule_id":"junctions_crs_present","status":"not_evaluated"}
```

## Canonical JSON

The Validation Result is written as one canonical JSON document: UTF-8, object
keys in sorted order, no whitespace between tokens and no trailing newline.
Numbers and strings follow [RFC 8785](https://www.rfc-editor.org/rfc/rfc8785).
The same Dataset Artifact and Validation Contract, validated by GeoLint with
the same [compatibility fingerprint](#provenance-fields), produce the same
bytes, so you can compare results with a checksum.

This is the result of the [failing first
validation](../getting-started/index.md#run-a-validation-that-fails), indented
for reading, with three of its four Findings and most of its Rule Outcomes
left out:

```json
{
  "findings": [
    {
      "details": {
        "distance_m": 1,
        "endpoint": [0, 0],
        "max_distance_m": 0.5,
        "nearest_target_feature_ref": {"index": 0}
      },
      "diagnostic_geometry": {"coordinates": [0, 0], "type": "Point"},
      "finding_id": "F000001",
      "message": "Endpoint 0 of feature 0 in layer 'lines' is not within 0.5 metres of an eligible feature in layer 'points'.",
      "rule_id": "endpoints_near_points",
      "severity": "error",
      "suggested_action": "Move each line endpoint within half a metre of a point.",
      "target": {"feature_ref": {"index": 0}, "kind": "feature", "layer": "lines"}
    }
  ],
  "provenance": {
    "compatibility_fingerprint": "135e2defd349600af18adbfd3d35ddf10d59b2133de2e4023e4d0f520736afb9",
    "compatibility_manifest": {
      "engine": {
        "build_content_sha256": "sha256:df9f10c04b1c15df36e186c1c4bcc655f25e741c1190d1614b4feb4addeaa9ce",
        "name": "geolint_core",
        "version": "0.2.0"
      },
      "native_stack": {
        "gdal": "3.12.4",
        "geos": "3.13.1",
        "numpy": "2.5.1",
        "proj": "9.5.1",
        "pyogrio": "0.13.0",
        "pyproj": "3.7.2",
        "shapely": "2.1.2"
      },
      "platform": {"byte_order": "little", "machine": "x86_64", "os_family": "Linux"},
      "python": {"implementation": "CPython", "version": "3.14.5"}
    },
    "dataset_artifact_sha256": "sha256:cca39e34ce9e72703cd9335f3b22e1f016dadb6d28edf54226913c53d0a4b5de",
    "details": {
      "dataset_artifact_format": "geopackage",
      "geometry_crs": "EPSG:2180",
      "validation_contract_id": "lines-and-points-strict",
      "validation_contract_schema_version": 1,
      "validation_contract_version": "1.0.0"
    },
    "engine_build_sha256": "sha256:df9f10c04b1c15df36e186c1c4bcc655f25e741c1190d1614b4feb4addeaa9ce",
    "engine_name": "geolint_core",
    "engine_version": "0.2.0",
    "validation_contract_sha256": "sha256:bcc658ceb64863c697088e000cd3f6c98971dda2892089975f15998559f27913"
  },
  "result_schema_version": 2,
  "rule_outcomes": [
    {"finding_count": 0, "root_blocking_finding_ids": [], "rule_id": "required_layers", "status": "completed"},
    {"finding_count": 4, "root_blocking_finding_ids": [], "rule_id": "endpoints_near_points", "status": "completed"}
  ],
  "summary": {
    "findings_blocking": 4,
    "findings_critical": 0,
    "findings_error": 4,
    "findings_info": 0,
    "findings_total": 4,
    "findings_warning": 0,
    "rules_completed": 15,
    "rules_declared": 15,
    "rules_not_evaluated": 0
  },
  "verdict": "fail"
}
```

The engine build checksum, the compatibility manifest and the fingerprint
describe the GeoLint build and the machine that ran the validation, so yours
may differ. The Dataset Artifact and Validation Contract checksums do not.

### Result fields

| Field | Value |
| --- | --- |
| `result_schema_version` | The version of this document's structure, `2`. |
| `verdict` | `pass` or `fail`. |
| `provenance` | What produced the result. See [Provenance fields](#provenance-fields). |
| `rule_outcomes` | One Rule Outcome per declared Rule, in declaration order. |
| `findings` | Every Finding, in `finding_id` order. |
| `summary` | Counts of Rules and Findings. |

### Finding fields

| Field | Value |
| --- | --- |
| `finding_id` | The Finding's identifier, such as `F000001`. |
| `rule_id` | The Rule that emitted it. |
| `severity` | `info`, `warning`, `error` or `critical`. |
| `message` | What is wrong. |
| `suggested_action` | The Rule's `suggested_action` from the Validation Contract. |
| `target` | What the Finding is about. See [Findings](#findings). |
| `details` | Facts specific to the Rule Type, listed on each Rule Type page. |
| `diagnostic_geometry` | A GeoJSON `Point` in the expected CRS locating the problem, or `null`. |

### Rule Outcome fields

| Field | Value |
| --- | --- |
| `rule_id` | The Rule. |
| `status` | `completed` or `not_evaluated`. |
| `finding_count` | How many Findings the Rule emitted. |
| `root_blocking_finding_ids` | For a Rule that was not evaluated, the blocking Findings that prevented it; otherwise empty. |

### Summary fields

| Field | Value |
| --- | --- |
| `rules_declared` | Rules in the Validation Contract. |
| `rules_completed` | Rules with status `completed`. |
| `rules_not_evaluated` | Rules with status `not_evaluated`. |
| `findings_total` | All Findings. |
| `findings_blocking` | Findings with severity `error` or `critical`. |
| `findings_info` | Findings with severity `info`. |
| `findings_warning` | Findings with severity `warning`. |
| `findings_error` | Findings with severity `error`. |
| `findings_critical` | Findings with severity `critical`. |

### Provenance fields

Result Provenance identifies exactly what produced the result. It never
contains the time, host name, user or file paths, so it does not change
between runs.

| Field | Value |
| --- | --- |
| `dataset_artifact_sha256` | The checksum of the Dataset Artifact bytes, as `sha256:<hex>`. |
| `validation_contract_sha256` | The checksum of the Validation Contract bytes. |
| `engine_name` | `geolint_core`. |
| `engine_version` | The GeoLint version, such as `0.2.0`. |
| `engine_build_sha256` | The checksum of the engine build. |
| `compatibility_manifest` | The engine, native GIS libraries, Python and platform that ran the validation. |
| `compatibility_fingerprint` | The checksum of the compatibility manifest. Results compare byte for byte only between runs with the same fingerprint. |
| `details` | The Dataset Artifact format, the Validation Contract identity and the CRS of `diagnostic_geometry`. |

`details.dataset_artifact_format` is `geopackage` or `shapefile_zip`, and
`details.geometry_crs` is the contract's `expected_crs`.

## Findings GeoPackage

With [`--findings`](../running-validations/index.md#outputs), GeoLint also
writes the Validation Result as a GeoPackage. It holds the same Findings as the
canonical JSON, so you can see them on a map. It is written for a PASS as well,
with an empty `findings` table, as a record of the check.

### Open it in QGIS

Add the Findings GeoPackage to a QGIS project next to the Dataset you
validated, with *Layer › Add Layer › Add Vector Layer…* or by dragging the file
onto the map. QGIS offers two tables:

- `findings`, a point layer in the Validation Contract's expected CRS. Findings
  with a `diagnostic_geometry` appear at that point; Findings without one, such
  as a missing Layer or field, have no geometry and appear only in the
  attribute table.
- `validation_result`, a table without geometry holding one row about the
  whole result.

Open the attribute table of `findings` and filter or sort on `rule_id`,
`severity` or `layer_name`, and use *Zoom Map to the Selected Rows* to find a
Finding on the map. Style the layer
by `severity` to tell blocking from non-blocking Findings at a glance.

### `findings` table

One row per Finding, in `finding_id` order.

| Column | Value |
| --- | --- |
| `fid` | The row number, from 1. |
| `finding_id` | The Finding's identifier, such as `F000001`. |
| `rule_id` | The Rule that emitted it. |
| `severity` | `info`, `warning`, `error` or `critical`. |
| `message` | What is wrong. |
| `suggested_action` | The Rule's `suggested_action`. |
| `target_kind` | `dataset`, `layer`, `field` or `feature`. |
| `layer_name` | The target Layer, or empty for a `dataset` target. |
| `field_name` | The target field, for a `field` target. |
| `feature_index` | The target feature's zero-based index, for a `feature` target. |
| `target_json` | The Finding's `target` as canonical JSON. |
| `details_json` | The Finding's `details` as canonical JSON. |
| `geom` | The `diagnostic_geometry` point, or empty. |

### `validation_result` table

Exactly one row.

| Column | Value |
| --- | --- |
| `id` | Always `1`. |
| `artifact_schema_version` | The version of the Findings GeoPackage structure, `2`. |
| `result_schema_version` | The version of the canonical JSON it was made from, `2`. |
| `verdict` | `pass` or `fail`. |
| `result_sha256` | The checksum of the canonical JSON published by the same run, as `sha256:<hex>`. |
| `dataset_artifact_sha256` | As in Result Provenance. |
| `validation_contract_sha256` | As in Result Provenance. |
| `validation_contract_id` | The Validation Contract's `contract_id`. |
| `validation_contract_version` | The Validation Contract's `contract_version`. |
| `compatibility_fingerprint` | As in Result Provenance. |
| `provenance_json` | The complete Result Provenance as canonical JSON. |

`result_sha256` ties the GeoPackage to its JSON: the SHA-256 checksum of the
canonical JSON file from the same run equals it.

## Exit codes

| Exit code | Meaning | Verdict |
| --- | --- | --- |
| `0` | **PASS**: the Validation Result has no blocking Findings. | PASS |
| `1` | **FAIL**: the Validation Result has at least one blocking Finding. | FAIL |
| `2` | **Technical Failure**: the Dataset Artifact could not be read, a limit or the deadline was exceeded, or the validation mechanism failed. | none |
| `3` | **Contract Validation Failure**: the Validation Contract could not be read or is invalid. | none |
| `4` | **Unsupported format**: the Dataset Artifact is neither a GeoPackage nor a ZIP of Shapefiles. This is a Technical Failure too. | none |
| `5` | **Artifact failure**: an output destination is unsafe, or the canonical JSON or Findings GeoPackage could not be published. | none, or the completed one |
| `64` | **Usage error**: missing or invalid arguments, flags or execution limits. | none |
| `130` | **Cancellation**: Ctrl+C before validation completed. | none |

An exit code of `5` after validation keeps the completed Verdict: GeoLint
states it in the error message and in the diagnostic's `details`. [Partial
publication](../running-validations/index.md#when-publishing-fails) describes
what was published.

## Error diagnostics

Every failure prints one message to standard error. By default the message is
text:

```console
$ geolint validate lines-and-points.gpkg --contract lines-and-points-strict.yml --limit max_findings=1
Validation exceeds a configured resource limit. [limit=max_findings, configured_value=1]
$ echo $?
2
```

With `--error-format json`, it is one line of JSON, the error diagnostic,
terminated by a newline:

```console
$ geolint validate not-a-dataset.gpkg --contract lines-and-points.yml --error-format json
{"cli_error_schema_version":2,"exit_code":4,"kind":"technical_failure","category":"unsupported_format","code":"unsupported_dataset_artifact_format","message":"Dataset Artifact content is not a supported format.","suggested_action":"Provide one GeoPackage or a ZIP archive containing Shapefiles.","details":{}}
```

Usage errors, such as a missing `--contract`, come from argument parsing and
are always printed as text, with exit code `64`.

### Diagnostic fields

| Field | Value |
| --- | --- |
| `cli_error_schema_version` | The version of the diagnostic's structure, `2`. |
| `exit_code` | The process exit code. |
| `kind` | What failed. See [Diagnostic kinds](#diagnostic-kinds). |
| `category` | Only for kinds `technical_failure` and `interrupted`: the [Technical Failure category](#technical-failure-categories). |
| `code` | A stable `lower_snake_case` identifier of the failure, for branching in scripts. |
| `message` | A human-readable description. The text of a code does not change between runs. |
| `suggested_action` | What to do about it. |
| `details` | Facts about this failure, such as the exceeded `limit` and its `configured_value`, or the contract diagnostics. Empty when there are none. |

Parse `kind`, `category` and `code`; treat `message` and `suggested_action` as
text for people.

### Diagnostic kinds

| Kind | Exit code | Meaning |
| --- | --- | --- |
| `cli_configuration_error` | `64` | The Execution Profile or a `--limit` or `--max-elapsed-seconds` override is invalid. Code `invalid_execution_profile`. |
| `contract_access_failure` | `3` | The Validation Contract could not be read from its path, or is empty. Code `contract_access_failed`. |
| `contract_validation_failure` | `3` | The Validation Contract is invalid. `details.diagnostics` lists each problem with its `code`, `path` and `message`; see [When a contract is rejected](../writing-contracts/index.md#when-a-contract-is-rejected). |
| `dataset_artifact_access_failure` | `2` | The Dataset Artifact could not be read from its path or standard input, or is empty. Code `dataset_artifact_access_failed`. |
| `technical_failure` | `2` or `4` | Validation could not complete. `category` says why. |
| `interrupted` | `130` | Validation was cancelled with Ctrl+C. `category` is `cancelled`. |
| `artifact_generation_failure` | `5` | An output could not be published. Code `invalid_artifact_destination` for a [refused destination](../running-validations/index.md#output-destinations), `validation_result_json_failed` or `findings_geopackage_failed` when [publishing fails](../running-validations/index.md#when-publishing-fails). |
| `cli_internal_error` | `2` | An unexpected error in GeoLint itself. Please report it. |

### Technical Failure categories

| Category | Exit code | Codes | Meaning |
| --- | --- | --- | --- |
| `unreadable_input` | `2` | `dataset_artifact_unreadable` | The Dataset Artifact is a supported format but cannot be read completely. `details` names its `format` and, where known, the `reason`, such as a [Shapefile ZIP rule](../running-validations/index.md#shapefile-zip-archives). |
| `unsupported_format` | `4` | `unsupported_dataset_artifact_format` | The Dataset Artifact is not a GeoPackage or a ZIP of Shapefiles. |
| `limit_exceeded` | `2` | `validation_work_limit_exceeded`, `validation_deadline_exceeded` | A resource limit or the deadline was exceeded. `details` names the `limit` and its `configured_value`. See [Execution limits](../execution-limits/index.md). |
| `cancelled` | `130` | `validation_cancelled` | Validation was interrupted. |
| `engine_failure` | `2` | `engine_internal_error`, `engine_resource_exhausted`, `validation_engine_failed` | The engine could not complete. Retry, and report the failure if it persists. |

## Schema versions

Each machine-readable output carries the version of its structure. A change to
a structure that could break a parser comes with a new version.

| Output | Version field | Version |
| --- | --- | --- |
| Canonical JSON Validation Result | `result_schema_version` | `2` |
| Findings GeoPackage | `artifact_schema_version` | `2` |
| Error diagnostic | `cli_error_schema_version` | `2` |

GeoLint 0.2.0 writes only these versions; version 1 of each is no longer
produced. Validation Contracts use their own `schema_version`, which is `1`,
and the exit codes are unchanged.

Version 2 of all three outputs shipped together with GeoLint 0.2.0. If you
parsed version 1, these names changed:

- Result Provenance identifies the input as `dataset_artifact_sha256` and names
  its format in `details.dataset_artifact_format`, in both the canonical JSON
  and the Findings GeoPackage.
- The Technical Failure codes are `dataset_artifact_unreadable` and
  `unsupported_dataset_artifact_format`, and the diagnostic for an unreadable
  path or standard input has code `dataset_artifact_access_failed`.
- [`field_types`](../rule-types/field_types.md) Findings give `expected_type`
  and `actual_type` as logical types, and `actual_source_type` as an object
  with `name` and `subtype`, so they read the same for every format.
