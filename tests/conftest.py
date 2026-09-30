from __future__ import annotations

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--require-linux-certification",
        action="store_true",
        help="Require reviewed Linux manifest, fingerprint and exact golden bytes.",
    )


@pytest.fixture
def valid_contract_bytes() -> bytes:
    # Baseline valid contract used as canonical fixture across determinism and negative tests.
    return b"""
schema_version: 1
contract_id: phase01-reference
contract_version: 1.0.0
expected_crs: EPSG:2180
rules:
  - rule_id: required_layers
    type: required_layers
    severity: error
    suggested_action: Add the missing layer.
    config:
      layers:
        - lines
"""
