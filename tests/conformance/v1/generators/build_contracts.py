"""Derive focused immutable contracts from the reviewed reference contract."""

from __future__ import annotations

import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT_DIR = ROOT / "contracts"


def _replace(source: bytes, old: bytes, new: bytes) -> bytes:
    if source.count(old) != 1:
        raise ValueError(f"Expected one contract declaration: {old!r}")
    return source.replace(old, new)


def build_contracts() -> dict[str, bytes]:
    reference = (CONTRACT_DIR / "reference.yml").read_bytes()
    reference_boundary = (
        b"boundary: {wkt: 'POLYGON ((0 0, 10 0, 10 10, 0 10, 0 6, 2 5, 0 4, 0 0))'}"
    )
    missing_layer_rule = b"""  - rule_id: absent_layer
    type: required_layers
    severity: SEVERITY
    suggested_action: Add the missing layer.
    config: {layers: [absent]}
"""
    missing_column = b"""schema_version: 1
contract_id: geolint-phase01-reference
contract_version: 1.0.0
expected_crs: EPSG:2180
rules:
  - rule_id: absent_column
    type: required_columns
    severity: error
    suggested_action: Add the absent field.
    config: {layer: lines, columns: [absent]}
  - rule_id: required_layers
    type: required_layers
    severity: error
    suggested_action: Add lines.
    config: {layers: [lines]}
"""
    return {
        "endpoint_strict.yml": _replace(reference, b"max_distance_m: 1}", b"max_distance_m: 0.5}"),
        "boundary_narrow.yml": _replace(
            reference, reference_boundary, b"boundary: {bbox: [0, 0, 9, 10]}"
        ),
        "boundary_wkt.yml": _replace(
            reference,
            reference_boundary,
            b"boundary: {wkt: 'POLYGON ((0 0, 10 0, 0 10, 0 0))'}",
        ),
        "field_type_mismatch.yml": _replace(
            reference, b"expected_type: string}", b"expected_type: integer}"
        ),
        "missing_column.yml": missing_column,
        "missing_layer_info.yml": reference + missing_layer_rule.replace(b"SEVERITY", b"info"),
        "missing_layer_warning.yml": reference
        + missing_layer_rule.replace(b"SEVERITY", b"warning"),
        "missing_layer_critical.yml": reference
        + missing_layer_rule.replace(b"SEVERITY", b"critical"),
        "invalid.yml": b"schema_version: 1\ncontract_id: INVALID\nunknown: value\n",
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    for name, data in build_contracts().items():
        path = CONTRACT_DIR / name
        if args.check:
            if path.read_bytes() != data:
                raise SystemExit(f"Contract differs from reviewed fixture: {name}")
        else:
            path.write_bytes(data)


if __name__ == "__main__":
    main()
