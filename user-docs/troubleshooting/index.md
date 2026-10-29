# Troubleshooting and CI

This page lists the errors GeoLint reports and how to fix them, then shows how
to gate incoming Datasets in a CI pipeline using exit codes.

## First, who is at fault

The exit code tells you where to look before you read any message:

| Exit code | At fault | What to do |
| --- | --- | --- |
| `0` | nothing | The Dataset conforms to the Validation Contract. |
| `1` | the data | The run worked and the Dataset has blocking Findings. Fix the data; see [Findings](../understanding-results/index.md#findings). |
| `2`, `4` | the input or the run | A Technical Failure: there is no Verdict. See below. |
| `3` | the Validation Contract | Fix the contract. See [Contract errors](#contract-errors). |
| `5` | an output destination | See [Output errors](#output-errors). |
| `64` | the command line | See [Usage errors](#usage-errors). |
| `130` | nobody | The run was interrupted. Rerun it. |

A FAIL is not an error: GeoLint did its job. Everything else on this page ends
without a Verdict, unless an output failed after validation had completed.

## Find your error

Each failure prints one message to standard error. Look it up in this table,
or with [`--error-format json`](../understanding-results/index.md#error-diagnostics)
look up the diagnostic's `kind`:

| Kind | Exit code | Messages | Section |
| --- | --- | --- | --- |
| `cli_configuration_error` | `64` | `Execution Profile is invalid.` and others naming the Execution Profile or an override | [Execution Profile errors](#execution-profile-errors) |
| `contract_access_failure` | `3` | `Validation Contract could not be read.`, `Validation Contract is empty.` | [Contract errors](#contract-errors) |
| `contract_validation_failure` | `3` | `Validation Contract is structurally or semantically invalid.` | [Contract errors](#contract-errors) |
| `dataset_artifact_access_failure` | `2` | `Dataset Artifact could not be read.`, `Dataset Artifact is empty.` | [Dataset Artifact errors](#dataset-artifact-errors) |
| `technical_failure` | `2`, `4` | `Dataset Artifact content is not a supported format.`, `Dataset Artifact could not be read completely.`, a limit or deadline, or the engine | [Dataset Artifact errors](#dataset-artifact-errors), [Limit errors](#limit-errors), [When GeoLint itself fails](#when-geolint-itself-fails) |
| `interrupted` | `130` | `Validation was cancelled.` | [Interruptions](#interruptions) |
| `artifact_generation_failure` | `5` | `An output destination is unsafe or could not be published.`, `The canonical JSON could not be published.`, `The Findings GeoPackage could not be created.` | [Output errors](#output-errors) |
| `cli_internal_error` | `2` | `The CLI could not complete validation.` | [When GeoLint itself fails](#when-geolint-itself-fails) |

## Usage errors

```console
$ geolint validate lines-and-points.gpkg
Usage: geolint validate [OPTIONS] DATASET_ARTIFACT
Try 'geolint validate --help' for help.

Error: Missing option '--contract' / '-c'.
```

A missing argument, an unknown flag or an invalid choice, such as
`--status sometimes`, exits with `64` before anything is read. These messages
come from argument parsing and are always text, even with
`--error-format json`. Check the command against the [CLI
reference](../cli-reference/index.md).

## Execution Profile errors

| Message | Fix |
| --- | --- |
| `Execution Profile could not be read.` | Check the `--execution-profile` path. |
| `Execution Profile is invalid.` | Give the file every member of the [format](../execution-limits/index.md#execution-profile-files), with positive values and nothing else. Start from the [default profile](../execution-limits/index.md#the-default-execution-profile). |
| `Resource Budget override is invalid.` | Write each `--limit` as `FIELD=VALUE` with a [limit name](../execution-limits/index.md#limits) and a positive whole number, and name each limit once. |
| `Execution Profile or override is invalid.` | Give `--max-elapsed-seconds` a positive number of seconds. |
| `Execution Profile has inconsistent resource limits.` | Raise the total along with its [per-item limit](../execution-limits/index.md#per-item-and-total-limits). |

These are checked first, so nothing else has been read or written.

## Contract errors

`Validation Contract could not be read.` or `Validation Contract is empty.`
means the `--contract` path is wrong, unreadable or names an empty file.

`Validation Contract is structurally or semantically invalid.` means GeoLint
read the contract and rejected it. Rerun with `--error-format json`:
`details.diagnostics` lists every problem with a `code`, a `path` into the
document such as `$.rules[1].config` and a `message`, as shown in [When a
contract is rejected](../writing-contracts/index.md#when-a-contract-is-rejected).
The most common codes:

| Diagnostic code | Fix |
| --- | --- |
| `malformed_yaml` | Fix the YAML syntax, such as indentation or an unclosed quote. |
| `unknown_field` | Remove or correct a misspelt field. The [Rule Type pages](../rule-types/index.md) list every allowed `config` field. |
| `missing_required_field` | Add the field named by `path`. |
| `unsupported_schema_version` | Set `schema_version: 1`. |
| `unknown_rule_type` | Use one of the [built-in Rule Types](../rule-types/index.md). |
| `invalid_rule_config` | Correct the Rule's `config` against its Rule Type page. |
| `duplicate_rule_id` | Give every Rule its own `rule_id`. |
| `invalid_expected_crs` | Write `expected_crs` as `EPSG:` and a number, such as `EPSG:2180`. |
| `missing_boundary` | Declare a [Boundary](../writing-contracts/index.md#boundary) for `coordinate_range` and `within_boundary` Rules. |
| `invalid_endpoint_crs` | Use a projected `expected_crs` in metres for [`endpoint_near_feature`](../rule-types/endpoint_near_feature.md). |
| `missing_prerequisite_provider` | Add the Rule that provides the prerequisite; see [Rules build on each other](../writing-contracts/index.md#rules-build-on-each-other). |
| `duplicate_prerequisite_provider` | Keep only one Rule that provides each prerequisite. |
| `non_blocking_prerequisite_provider` | Give the Rule that provides a prerequisite severity `error` or `critical`. |
| `repeated_rule_selector` | Merge two Rules of the same type that check exactly the same Layer or field. |

## Dataset Artifact errors

| Message | Exit code | Fix |
| --- | --- | --- |
| `Dataset Artifact could not be read.` | `2` | Check the `DATASET_ARTIFACT` path, or that standard input is connected when you pass `-`. |
| `Dataset Artifact is empty.` | `2` | The file or standard input has no bytes. Check the download or the upstream command. |
| `Dataset Artifact content is not a supported format.` | `4` | Provide a GeoPackage or a ZIP of Shapefiles. GeoLint looks at the content, so renaming a file does not help. An HTML error page saved under a `.gpkg` name ends here too. |
| `Dataset Artifact could not be read completely.` | `2` | The format was recognised but the content is damaged or breaks a rule. `details.format` and `details.reason` say which; see below. |

For a ZIP of Shapefiles, `details.reason` names the [archive
rule](../running-validations/index.md#shapefile-zip-archives) that was broken,
such as `incomplete_shapefile` for a Shapefile without its `.dbf`. Fix the
archive and validate it again. Without a `reason`, the file is damaged: open
it in QGIS or with `ogrinfo` to confirm, and ask for a new copy.

## Limit errors

```console
$ geolint validate lines-and-points.gpkg --contract lines-and-points.yml --limit max_source_bytes=10
Validation exceeds a configured resource limit. [limit=max_source_bytes, configured_value=10]
```

`Validation exceeds a configured resource limit.` or `Validation exceeded its
execution deadline.` means the Dataset needs more than the Execution Profile
allows. The message names the limit. Raise it with `--limit`, or
`--max-elapsed-seconds` for the deadline, and rerun; see [Execution
limits](../execution-limits/index.md#when-a-limit-is-exceeded).

When the limit is `max_findings`, the Dataset produced more Findings than
allowed. That usually means the data is badly broken, or a Rule checks the
wrong Layer or field, so look at the Validation Contract before raising it.

## When GeoLint itself fails

`Validation engine could not complete.`, `Validation engine resources were
exhausted.`, `Validation engine could not complete an operation.` and `The CLI
could not complete validation.` mean GeoLint itself could not finish. They say
nothing about the data. Rerun once; resources exhausted usually means the
machine ran out of memory, so lower the limits or give the run more memory. If
the failure persists with the same Dataset Artifact and Validation Contract,
report it with the full `--error-format json` diagnostic.

## Interruptions

`Validation was cancelled.` with exit code `130` means the run received Ctrl+C
before validation completed. Nothing was written. Rerun it; see
[Ctrl+C](../execution-limits/index.md#ctrlc).

## Output errors

`An output destination is unsafe or could not be published.` means a `--json`
or `--findings` path is refused: its directory does not exist, the file already
exists, or it names an input. GeoLint usually reports it before validation
starts. When the path changes during validation, for example because another
process creates the file, it is reported after validation, and the message
ends with the completed Verdict. Fix the path, or add [`--replace`](../running-validations/index.md#existing-files-and-replace)
to overwrite an existing file. See [Output
destinations](../running-validations/index.md#output-destinations) for every
rule.

`The canonical JSON could not be published.` or `The Findings GeoPackage could
not be created.` happens after validation, typically on a full disk or a
directory that is not writable. The message ends with the completed Verdict,
and [When publishing fails](../running-validations/index.md#when-publishing-fails)
says which output was published.

## Using GeoLint in CI

A CI job gates a Dataset on the exit code: `0` lets it through, anything else
stops it. Branch on the code when you want to tell a FAIL, which the data
supplier must fix, from a broken contract or a Technical Failure, which you
must fix.

This GitHub Actions workflow validates a Dataset Artifact committed to the
repository whenever it or its Validation Contract changes, fails the job
unless the Verdict is PASS, and keeps the canonical JSON and the Findings
GeoPackage as a downloadable artifact of the run:

```yaml title=".github/workflows/validate-dataset.yml"
--8<-- "user-docs/examples/github-actions/validate-dataset.yml"
```

To adapt it:

- Set `DATASET_ARTIFACT` and `VALIDATION_CONTRACT` to your files, and the
  `paths` filters to where they live.
- GeoLint's repository is private, so the install step needs a token with read
  access to it. Store a fine-grained personal access token as the
  `GEOLINT_REPO_TOKEN` secret. GitHub does not pass secrets to pull requests
  from forks, so on those the install step fails. To pin a version, append `@`
  and a commit or tag to the URL.
- `--max-elapsed-seconds 900` keeps GeoLint's own [deadline](../execution-limits/index.md#the-deadline)
  inside the job's `timeout-minutes`, so a slow run ends in a reported
  Technical Failure instead of being killed.
- `--status always` keeps the [status report](../running-validations/index.md#status-output)
  in the job log, because standard error is not a terminal in CI.
- The `case` turns each exit code into an annotation on the run. The step
  exits with GeoLint's own code, so the job fails on anything but `0`.

For an orchestrator that classifies failures itself, add `--error-format json`
and parse the `kind`, `category` and `code` of the [error
diagnostic](../understanding-results/index.md#diagnostic-fields) instead of
the message. When a run fails, standard error then holds only that one line
of JSON, even with `--status always`, except for [usage
errors](#usage-errors), which are always text.
