"""The process's standard streams, looked up when called.

Callers reach these through the module, so tests can substitute one stream, and
Click's CliRunner, which swaps the sys streams during an invocation, is honoured.
"""

from __future__ import annotations

import sys
from typing import BinaryIO


def binary_stdin() -> BinaryIO:
    return sys.stdin.buffer


def binary_stdout() -> BinaryIO:
    return sys.stdout.buffer


def stderr_is_terminal() -> bool:
    return sys.stderr.isatty()
