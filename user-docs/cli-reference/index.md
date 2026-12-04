# CLI reference

GeoDit is one command-line tool, `geodit`, with one command, `validate`. The
`validate` section below is generated from the installed command, so it is the
same text `geodit validate --help` prints.

`geodit --version` prints the installed version, and `geodit --help` lists
the commands. `geodit v` is a short alias of `geodit validate` for
interactive use; it takes the same arguments and flags.

::: mkdocs-click
    :module: geodit_cli.main
    :command: click_validate
    :prog_name: geodit validate
    :depth: 1
    :style: plain

## Where each flag is described

| Flag | Described in |
| --- | --- |
| `DATASET_ARTIFACT`, `-` | [Running validations: inputs](../running-validations/index.md#inputs) |
| `--contract`, `-c` | [Writing contracts](../writing-contracts/index.md) |
| `--json`, `--findings` | [Running validations: outputs](../running-validations/index.md#outputs) |
| `--replace` | [Running validations: existing files and `--replace`](../running-validations/index.md#existing-files-and-replace) |
| `--execution-profile`, `--limit`, `--max-elapsed-seconds` | [Execution limits](../execution-limits/index.md) |
| `--status` | [Running validations: status output](../running-validations/index.md#status-output) |
| `--error-format` | [Understanding results: error diagnostics](../understanding-results/index.md#error-diagnostics) |

Every exit code is listed in [Understanding results](../understanding-results/index.md#exit-codes).
