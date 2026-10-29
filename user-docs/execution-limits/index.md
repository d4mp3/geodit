# Execution limits

Every Validation Run applies an Execution Profile: a set of resource limits and
a deadline. The Execution Profile decides only whether a run completes or ends
in a Technical Failure, never what a Validation Result says. A run that
completes gives the same Validation Result under any Execution Profile, so you
can raise a limit without changing the Verdict.

The Execution Profile belongs to whoever runs the validation, not to the
Validation Contract. You choose it on the command line:

| Flag | Effect |
| --- | --- |
| none | The [default Execution Profile](#the-default-execution-profile). |
| `--execution-profile PATH` | A complete [Execution Profile file](#execution-profile-files) replaces the default. |
| `--limit FIELD=VALUE` | Overrides one [limit](#limits). Repeatable. |
| `--max-elapsed-seconds SECONDS` | Overrides the [deadline](#the-deadline). |

## The default Execution Profile

Without flags, GeoLint applies its built-in default: a Dataset Artifact of up
to 150 MiB, a million features, ten million coordinates, a hundred thousand
Findings, and a deadline of ten minutes. This file holds exactly the default
Execution Profile, so you can copy it as a starting point:

```json title="execution-profile.json"
--8<-- "user-docs/examples/execution-profile.json"
```

## Limits

Each limit is a positive whole number. A run that needs more than a limit
allows ends in a Technical Failure that [names the
limit](#when-a-limit-is-exceeded).

| Limit | What it bounds |
| --- | --- |
| `max_source_bytes` | The size of the Dataset Artifact in bytes, read from a file or standard input. |
| `max_archive_entries` | The number of members in a ZIP of Shapefiles. |
| `max_archive_uncompressed_bytes` | The total uncompressed size of the members of a ZIP of Shapefiles, in bytes. |
| `max_layers` | The number of Layers in the Dataset. |
| `max_fields_per_layer` | The number of fields in one Layer. |
| `max_features_per_layer` | The number of features in one Layer. |
| `max_total_features` | The number of features in all Layers together. |
| `max_coordinates_per_feature` | The number of coordinates in one feature's geometry. |
| `max_total_coordinates` | The number of coordinates in all geometries together. |
| `max_variable_width_value_bytes` | The size of one text or binary field value, in bytes. |
| `max_total_variable_width_bytes` | The size of all text and binary field values together, in bytes. |
| `max_findings` | The number of Findings in the Validation Result. |
| `max_spatial_candidate_pairs_per_rule` | The number of candidate pairs one Rule compares spatially, such as a line endpoint and a nearby feature in [`endpoint_near_feature`](../rule-types/endpoint_near_feature.md). |
| `max_total_spatial_candidate_pairs` | The number of candidate pairs all Rules compare spatially together. |
| `max_elapsed_seconds` | The [deadline](#the-deadline) of validation in seconds. Unlike the other limits, it may be a fraction, such as `0.5`. |

### Per-item and total limits

A per-item limit may not be larger than its total:

| Per-item limit | Must not exceed |
| --- | --- |
| `max_features_per_layer` | `max_total_features` |
| `max_coordinates_per_feature` | `max_total_coordinates` |
| `max_variable_width_value_bytes` | `max_total_variable_width_bytes` |
| `max_spatial_candidate_pairs_per_rule` | `max_total_spatial_candidate_pairs` |

### Datasets with many Findings

`max_findings` counts every Finding, blocking or not. A Dataset with more
Findings than `max_findings` ends in a Technical Failure, not a FAIL, so keep
it well above the number of Findings you expect from a broken Dataset.

## Execution Profile files

`--execution-profile PATH` reads a complete Execution Profile from a JSON file
and uses it instead of the default. The file must have exactly these members,
as in the [example above](#the-default-execution-profile):

- `execution_profile_schema_version`: `1`, the only version;
- `resource_budget`: an object with every limit except `max_elapsed_seconds`,
  each a positive integer;
- `execution_control`: an object with only `max_elapsed_seconds`, a positive
  number.

A missing, unknown or repeated member, or a value that is not positive, makes
the whole file invalid. Partial files are not merged with the default: to
change a few limits, copy the default file and edit it, or use `--limit`.

## Overriding single limits

`--limit FIELD=VALUE` overrides one limit for one run, on top of the default
Execution Profile or the file given with `--execution-profile`. Repeat it for
several limits, naming each limit at most once. `VALUE` is a positive whole
number written in digits:

```bash
geolint validate parcels.gpkg --contract parcels.yml \
  --limit max_features_per_layer=2000000 \
  --limit max_total_features=2000000
```

Raising a per-item limit above its total is refused, so raise the total with
it, as above. `--max-elapsed-seconds SECONDS` overrides the deadline the same
way:

```bash
geolint validate parcels.gpkg --contract parcels.yml --max-elapsed-seconds 1800
```

`max_elapsed_seconds` is not accepted by `--limit`.

## When the Execution Profile is invalid

GeoLint checks the Execution Profile and every override before it checks the
output destinations or reads the Validation Contract or the Dataset Artifact.
An invalid one ends the run with exit code `64` and nothing else happens:

```console
$ geolint validate lines-and-points.gpkg --contract lines-and-points.yml --limit max_findings=0
Resource Budget override is invalid.
$ echo $?
64
```

| Message | What is wrong |
| --- | --- |
| `Execution Profile could not be read.` | The `--execution-profile` file does not exist or cannot be read. |
| `Execution Profile is invalid.` | The file is not valid JSON or does not have exactly the [required members](#execution-profile-files) with positive values. |
| `Resource Budget override is invalid.` | A `--limit` is not `FIELD=VALUE`, names an unknown limit, repeats a limit or has a value that is not a positive whole number. |
| `Execution Profile or override is invalid.` | `--max-elapsed-seconds` is not a positive number. |
| `Execution Profile has inconsistent resource limits.` | A [per-item limit](#per-item-and-total-limits) is larger than its total. |

With [`--error-format json`](../understanding-results/index.md#error-diagnostics)
the diagnostic has kind `cli_configuration_error` and code
`invalid_execution_profile`.

## When a limit is exceeded

A run that exceeds a limit or the deadline ends in a Technical Failure with
exit code `2`. It produces no Validation Result and no Verdict, and writes
neither output. The error names the limit and the value it was set to:

```console
$ geolint validate lines-and-points.gpkg --contract lines-and-points.yml --limit max_source_bytes=10
Validation exceeds a configured resource limit. [limit=max_source_bytes, configured_value=10]
$ echo $?
2
```

With `--error-format json`, `details` holds the same facts:

```json
{"cli_error_schema_version":2,"exit_code":2,"kind":"technical_failure","category":"limit_exceeded","code":"validation_work_limit_exceeded","message":"Validation exceeds a configured resource limit.","suggested_action":"Inspect the Dataset Artifact and execution limits.","details":{"limit":"max_source_bytes","configured_value":10}}
```

| Code | `details.limit` |
| --- | --- |
| `validation_work_limit_exceeded` | One of the resource limits, such as `max_findings`. |
| `validation_deadline_exceeded` | `max_elapsed_seconds`. |

Raise the named limit, and its total if it is a per-item limit, then rerun. A
Technical Failure says nothing about whether the Dataset conforms to the
Validation Contract.

## The deadline

`max_elapsed_seconds` limits how long validation itself may take. The clock
starts once the Validation Contract is loaded and the Dataset Artifact has been
read, so neither a slow standard input nor publishing the outputs counts
towards it. A run still validating when the deadline passes ends with code
`validation_deadline_exceeded` and exit code `2`.

## Ctrl+C

Ctrl+C asks GeoLint to stop. GeoLint notices it at its next check during
validation and ends the run as a Technical Failure with exit code `130`, kind
`interrupted` and code `validation_cancelled`, writing neither output:

```console
$ geolint validate parcels.gpkg --contract parcels.yml
^CValidation was cancelled.
$ echo $?
130
```

Ctrl+C pressed while GeoLint is still reading the Dataset Artifact takes effect
when validation starts. Neither Ctrl+C nor the deadline can stop GeoLint while
it waits for standard input that never ends, such as a stalled upload stream;
only the supervisor that started it can. Once validation has completed, Ctrl+C changes nothing:
GeoLint publishes the outputs and exits with the code of the Verdict. If the
deadline has also passed when GeoLint notices Ctrl+C, it reports the deadline.

## Checks between native calls

GeoLint checks the limits, the deadline and Ctrl+C between steps of its own
work and after each call into the native GIS libraries, GDAL and GEOS. It
cannot stop such a call while it runs. One long native call, such as reading a
very large Layer or an operation on a very complex geometry, can therefore
overrun the deadline, and Ctrl+C takes effect only when the call returns.

The Execution Profile also bounds the work GeoLint does, not the memory or CPU
the process uses. When you need hard guarantees, enforce them from outside,
with the supervisor that starts GeoLint: `timeout-minutes` in GitHub Actions,
the `timeout` command, or the memory limit of a container. Set
`max_elapsed_seconds` comfortably below the supervisor's time limit, so that a
slow run normally ends in a reported `validation_deadline_exceeded` rather than
being killed.

Because publication is
[atomic](../running-validations/index.md#existing-files-and-replace), even a
killed run leaves each output destination with either its previous file or the
complete new one. It may leave a hidden temporary file beside it, named after
the destination with a leading `.`.
