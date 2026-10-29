# Running validations

Every validation is one `geolint validate` command: a Dataset Artifact, a
Validation Contract, and the outputs you want. This page covers the inputs
GeoLint accepts, the outputs it publishes and how, what happens when publishing
fails, and the status output. The [CLI reference](../cli-reference/index.md)
lists every flag.

```bash
geolint validate DATASET_ARTIFACT --contract CONTRACT [--json PATH] [--findings PATH] [--replace]
```

## Inputs

### Dataset Artifact

`DATASET_ARTIFACT` is the path to one file holding the whole Dataset:

- a **GeoPackage**, where each vector layer is a Layer;
- a **ZIP archive of Shapefiles**, where each Shapefile is a Layer named after
  its file name without the extension.

GeoLint recognises the format from the file's content, not its name, so a
GeoPackage called `delivery.zip` is still validated as a GeoPackage. Anything
else is a Technical Failure with exit code `4`:

```console
$ geolint validate notes.txt --contract lines-and-points.yml
Dataset Artifact content is not a supported format.
$ echo $?
4
```

GeoLint reads the Dataset Artifact once, into memory, and validates exactly the
bytes it read. Their SHA-256 checksum identifies the Dataset Artifact in the
[Result Provenance](../understanding-results/index.md#provenance-fields). A
Dataset Artifact larger than the `max_source_bytes` [execution
limit](../execution-limits/index.md) ends in a Technical Failure with exit
code `2`.

### Shapefile ZIP archives

A ZIP archive of Shapefiles must follow these rules. Breaking one is a
Technical Failure with exit code `2`; with
[`--error-format json`](../understanding-results/index.md#error-diagnostics),
`details.reason` names the rule.

| Rule | `reason` when broken |
| --- | --- |
| The archive contains only `.shp`, `.shx`, `.dbf`, `.prj` and `.cpg` files, optionally in folders. | `unsupported_archive_member` |
| Every Shapefile has its `.shp`, `.shx` and `.dbf` files. | `incomplete_shapefile` |
| The archive contains at least one Shapefile. | `no_shapefile`, or `empty_archive` for an empty archive |
| No two Shapefiles share a name, ignoring case, even in different folders. | `ambiguous_layer_names` |
| No two members share a path, ignoring case. | `duplicate_archive_member` |
| Member paths are relative, without `..`, and members are not encrypted, links or devices. | `unsafe_archive_member` |
| No two fields of a Shapefile share a name, ignoring case. | `ambiguous_field_names` |

The `.prj` file is optional. A Shapefile without one has no CRS, which a
[`crs_present`](../rule-types/crs_present.md) Rule reports as a Finding. A
`.cpg` file names the encoding of the `.dbf` text fields.

### Standard input

Pass `-` as `DATASET_ARTIFACT` to read the Dataset Artifact from standard input,
for example when streaming it from object storage without a temporary file:

```bash
aws s3 cp s3://deliveries/roads.gpkg - | geolint validate - --contract contract.yml
```

GeoLint reads standard input to its end before validating, stopping early only
when it exceeds the `max_source_bytes` limit, and recognises the format from
the content as for a file.

### Validation Contract

`--contract` (or `-c`) is the path to the Validation Contract YAML file. It is
required, and GeoLint never looks for a contract on its own. [Writing
contracts](../writing-contracts/index.md) describes the format. A contract
that cannot be read or is invalid is a Contract Validation Failure with exit
code `3`, and no Dataset Artifact is read.

`--execution-profile`, `--limit` and `--max-elapsed-seconds` set the resource
limits and deadline of the run; see [Execution limits](../execution-limits/index.md).

## Outputs

A completed validation publishes up to two outputs:

| Output | Flag | Default |
| --- | --- | --- |
| The canonical JSON Validation Result | `--json PATH`, or `--json -` for standard output | standard output |
| The Findings GeoPackage | `--findings PATH` | not written |

The canonical JSON is always published. On standard output it is the only
thing written, without a trailing newline, so you can pipe it to another tool:

```bash
geolint validate roads.gpkg --contract contract.yml | jq '.summary'
```

With `--json PATH`, standard output stays empty. The Findings GeoPackage is
written only when you ask for it, for a PASS as well as a FAIL. [Understanding
results](../understanding-results/index.md) describes both.

When a run ends without a Validation Result, in a Contract Validation Failure or
a Technical Failure, neither output is written.

### Output destinations

GeoLint checks each `--json` and `--findings` path before it reads the
Validation Contract or the Dataset Artifact, and again just before publishing
to it. A path is refused when:

- its parent directory does not exist;
- it already exists, unless you pass [`--replace`](#existing-files-and-replace);
- it exists but is not a regular file, such as a directory or a symbolic link;
- it is the Validation Contract, the Dataset Artifact or the Execution Profile;
- `--json` and `--findings` name the same file.

A refused path ends the run with exit code `5` before validation starts, so
there is no Verdict:

```console
$ geolint validate lines-and-points.gpkg --contract lines-and-points.yml --json result.json
An output destination is unsafe or could not be published.
$ echo $?
5
```

## Existing files and `--replace`

Without `--replace`, GeoLint never overwrites a file. With it, an existing
regular file at `--json` or `--findings` is replaced; directories, links and
other special files are still refused.

Either way, publication is atomic. GeoLint writes each output to a temporary
file in the destination's directory, flushes it to disk, verifies its content,
and only then moves it into place in one step. Another process reading the
destination sees either the previous file or the complete new one, never a
partly written file, and a failed run leaves no temporary files behind. Without
`--replace`, a file that another process creates at the destination while
GeoLint validates is not overwritten either: publishing it fails instead.

## When publishing fails

GeoLint publishes the canonical JSON first and the Findings GeoPackage second,
both after validation has completed. A failure while publishing exits with
code `5`, but cannot change the Verdict: GeoLint reports it with the error.

| What failed | Canonical JSON | Findings GeoPackage |
| --- | --- | --- |
| The canonical JSON | not published; an existing file is left unchanged | not published |
| The Findings GeoPackage | published | not published; an existing file is left unchanged |

For example, when the Findings GeoPackage's directory is not writable:

```console
$ geolint validate lines-and-points.gpkg --contract lines-and-points-strict.yml --json result.json --findings read-only/findings.gpkg
The Findings GeoPackage could not be created. Completed Verdict: FAIL.
$ echo $?
5
```

`result.json` holds the complete Validation Result. With
`--error-format json`, `details` states the Verdict and which outputs were
published:

```json
{"cli_error_schema_version":2,"exit_code":5,"kind":"artifact_generation_failure","code":"findings_geopackage_failed","message":"The Findings GeoPackage could not be created.","suggested_action":"Choose a writable Findings GeoPackage destination.","details":{"verdict":"fail","json_committed":true,"findings_committed":false}}
```

A pipeline that needs both outputs should treat exit code `5` as a failure of
the run and, when `json_committed` is `true`, may still read the Verdict from
the canonical JSON.

## Status output

Besides the outputs, GeoLint can print a short human-readable report to
standard error. `--status` controls it:

| `--status` | The report is printed |
| --- | --- |
| `auto` (default) | only when standard error is a terminal |
| `always` | always, also when standard error is redirected to a file or a CI log |
| `never` | never |

With the default `--error-format text`, the report starts with
`Validating Dataset Artifact…` when the run begins. When validation completes,
it shows the Verdict, the Finding counts, the Validation Contract identity,
where the outputs went, a preview of at most ten Findings (the blocking ones
for a FAIL, all of them for a PASS) and where the complete Findings are.
[Getting started](../getting-started/index.md#run-a-validation-that-fails)
shows a complete one. The canonical JSON always has every Finding.

In CI, standard error is usually not a terminal, so `auto` prints nothing; add
`--status always` to keep the report in the job log. Error messages are printed
whatever `--status` says. `--error-format` chooses their format; see [Error
diagnostics](../understanding-results/index.md#error-diagnostics).
