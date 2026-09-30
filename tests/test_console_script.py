from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def test_installed_console_script_exposes_click_validation() -> None:
    script = Path(sys.executable).parent / ("geolint.exe" if sys.platform == "win32" else "geolint")
    corpus = Path(__file__).parent / "corpus" / "json_v1"
    package = corpus / "point.gpkg"
    contract = corpus / "pass.yml"

    def invoke(*args: str) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run([str(script), *args], capture_output=True, check=False)

    root_help = invoke("--help")
    validate_help = invoke("validate", "--help")
    alias_help = invoke("v", "--help")
    validation = invoke("validate", str(package), "-c", str(contract))
    alias = invoke("v", str(package), "-c", str(contract))
    parser_error = invoke("unknown")

    assert root_help.returncode == validate_help.returncode == alias_help.returncode == 0
    assert b"validate" in root_help.stdout and b"v" in root_help.stdout
    assert b"--install-completion" not in root_help.stdout
    assert b"DELIVERY_PACKAGE" in validate_help.stdout
    assert b"--contract" in alias_help.stdout
    assert validation.returncode == alias.returncode == 0
    assert validation.stdout == alias.stdout
    assert validation.stdout.startswith(b'{"findings":')
    assert validation.stderr == alias.stderr == b""
    assert parser_error.returncode == 64
    assert parser_error.stdout == b""
    assert parser_error.stderr
