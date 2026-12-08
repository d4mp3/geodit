# Reper

[![PyPI](https://img.shields.io/pypi/v/reper.svg)](https://pypi.org/project/reper/)
[![Python](https://img.shields.io/pypi/pyversions/reper.svg)](https://pypi.org/project/reper/)
[![License](https://img.shields.io/pypi/l/reper.svg)](https://github.com/d4mp3/reper/blob/main/LICENSE)

**Reper** checks whether a spatial Dataset conforms to a declarative Validation
Contract. It validates a GeoPackage or a ZIP of Shapefiles against the schema, CRS,
Boundary and geometry rules you declare in YAML, and reports a PASS or FAIL Verdict
with Findings you can open in QGIS.

**Documentation: <https://d4mp3.github.io/reper/>**

## Installation

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then install
Reper as a command-line tool. uv provides Python 3.14 if your machine does not
have it.

```bash
uv tool install reper
```

## Example

```bash
reper validate roads.gpkg --contract contract.yml --findings findings.gpkg
```

Reper writes the canonical JSON Validation Result to standard output and the
Findings GeoPackage to `findings.gpkg`. It exits with `0` for PASS, `1` for FAIL,
and other codes for failures that stopped the run.

See the [documentation](https://d4mp3.github.io/reper/) for writing contracts,
the Rule Types, the CLI reference and CI usage.

## Contributing

Development setup, tests, certification and engine internals are described in
[CONTRIBUTING.md](CONTRIBUTING.md).
