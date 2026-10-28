# GeoLint

GeoLint checks whether a spatial Dataset conforms to a declarative Validation
Contract. You describe your data-quality requirements once, in YAML, and GeoLint
validates a GeoPackage or a ZIP of Shapefiles against them. A completed run
returns a Verdict, PASS or FAIL, backed by Findings that point to the Layer,
field or feature at fault.

```bash
geolint validate roads.gpkg --contract contract.yml --findings findings.gpkg
```

The command writes a canonical JSON Validation Result to standard output, exits
with a code your pipeline can branch on, and publishes a Findings GeoPackage you
can open in QGIS to see where each failure is.

## Who this is for

- **GIS analysts** who receive spatial data and need to check it against an
  agreed schema, CRS, Boundary and geometry quality before using it.
- **Data engineers** who want to gate incoming Datasets in a pipeline or CI job
  using exit codes and machine-readable results.

The documentation assumes you know GIS. It does not teach YAML or the terminal.

## Where to go next

| If you want to | Read |
| --- | --- |
| Install GeoLint and run a first validation | [Getting started](getting-started/index.md) |
| Encode your data-quality requirements | [Writing contracts](writing-contracts/index.md) |
| Look up a Rule Type and its parameters | [Rule Types](rule-types/index.md) |
| Choose inputs, outputs and status modes | [Running validations](running-validations/index.md) |
| Interpret a Verdict, Findings or an exit code | [Understanding results](understanding-results/index.md) |
| Look up a command or flag | [CLI reference](cli-reference/index.md) |
| Validate large Datasets within resource limits | [Execution limits](execution-limits/index.md) |
| Learn the vocabulary | [Concepts](concepts/index.md) |
| Fix an error or use GeoLint in CI | [Troubleshooting and CI](troubleshooting/index.md) |

## Versions described

This documentation describes GeoLint **0.2.0**: Validation Result schema
version 2, Findings GeoPackage schema version 2 and CLI error schema version 2.

!!! info "Local Validation"
    GeoLint performs Local Validation against a contract you supply. A PASS
    tells you the Dataset meets that contract; it does not carry the authority
    of a formal delivery acceptance.
