from __future__ import annotations

import os
import stat
import sys
from collections.abc import Iterator
from pathlib import Path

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


@pytest.fixture
def read_only_directory(tmp_path: Path) -> Iterator[Path]:
    """A directory this user can list but not write, so publishing into it fails."""

    if sys.platform == "win32" or os.geteuid() == 0:
        pytest.skip("directory permissions do not stop this user from writing")
    directory = tmp_path / "read-only"
    directory.mkdir()
    directory.chmod(stat.S_IRUSR | stat.S_IXUSR)
    yield directory
    directory.chmod(stat.S_IRWXU)
