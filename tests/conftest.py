from __future__ import annotations

import pytest

from support.contracts import contract, rule


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--require-linux-certification",
        action="store_true",
        help="Require reviewed Linux manifest, fingerprint and exact golden bytes.",
    )


@pytest.fixture
def valid_contract_bytes() -> bytes:
    # Baseline valid contract used as canonical fixture across determinism and negative tests.
    return contract(
        rule(
            "required_layers",
            "required_layers",
            "{layers: [lines]}",
            suggested_action="Add the missing layer.",
        )
    )
