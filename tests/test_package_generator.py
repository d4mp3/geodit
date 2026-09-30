from __future__ import annotations

import platform
from pathlib import Path
from shutil import copytree
from subprocess import run
from sys import executable
from zipfile import ZIP_STORED, ZipFile

import pytest

ROOT = Path(__file__).parent.parent
CORPUS = Path("tests/conformance/v1")


@pytest.mark.skipif(
    platform.system() != "Linux" or platform.machine() != "x86_64",
    reason="Byte-exact input production is supported on Linux x86-64.",
)
@pytest.mark.parametrize(
    "name", ["baseline.zip", "missing_line_crs.zip", "incomplete.zip", "unsafe.zip"]
)
def test_package_check_rejects_compression_drift_without_rewriting_inputs(
    tmp_path: Path, name: str
) -> None:
    corpus = tmp_path / CORPUS
    copytree(ROOT / CORPUS, corpus)
    (tmp_path / ".cache").symlink_to(ROOT / ".cache", target_is_directory=True)
    package = corpus / "packages" / name
    with ZipFile(package) as archive:
        members = [(member, archive.read(member)) for member in archive.infolist()]
    with ZipFile(package, "w") as archive:
        for member, data in members:
            member.compress_type = ZIP_STORED
            archive.writestr(member, data)
    before = {path.name: path.read_bytes() for path in package.parent.iterdir()}

    completed = run(
        [executable, str(corpus / "generators" / "build_packages.py"), "--check"],
        capture_output=True,
        check=False,
        timeout=30,
    )

    assert completed.returncode == 1
    assert completed.stderr.decode() == f"Package differs from reviewed fixture: {name}\n"
    assert {path.name: path.read_bytes() for path in package.parent.iterdir()} == before
