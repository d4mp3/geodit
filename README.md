# GeoLint

![Status](https://img.shields.io/badge/Status-Active-green.svg)
![Python](https://img.shields.io/badge/Python-3.14-blue.svg)
![Click](https://img.shields.io/badge/Click-8.4.1-lightgrey.svg)

**GeoLint** checks whether a spatial Dataset conforms to a declarative Validation
Contract. It validates a GeoPackage or a ZIP of Shapefiles against the schema, CRS,
Boundary and geometry rules you declare in YAML, and reports a PASS or FAIL Verdict
with Findings you can open in QGIS.

**Documentation: <https://d4mp3.github.io/geolint/>**

## Installation

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), then install
GeoLint as a command-line tool. uv provides Python 3.14 if your machine does not
have it. The repository is private, so Git needs credentials with read access
to it.

```bash
uv tool install git+https://github.com/d4mp3/geolint
```

## Example

```bash
geolint validate roads.gpkg --contract contract.yml --findings findings.gpkg
```

GeoLint writes the canonical JSON Validation Result to standard output and the
Findings GeoPackage to `findings.gpkg`. It exits with `0` for PASS, `1` for FAIL,
and other codes for failures that stopped the run.

See the [documentation](https://d4mp3.github.io/geolint/) for writing contracts,
the Rule Types, the CLI reference and CI usage.

## Contributing

Development setup, tests, certification and engine internals are described in
[CONTRIBUTING.md](CONTRIBUTING.md).
