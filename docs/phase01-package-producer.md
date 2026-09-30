# Phase 01 Delivery Package producer diagnosis (#47)

The failure in [run 36725713202](https://github.com/d4mp3/geolint/actions/runs/36725713202),
revision `f4830b1253b79ac3e2458d9ae962fb51de1d5b67`, was reproduced with
the same uv 0.12.21 managed CPython 3.14.5 and locked dependencies. The focused
command took less than two seconds and exited 1:

```text
python tests/conformance/v1/generators/build_packages.py --check
Package differs from reviewed fixture: baseline.zip
```

The unchanged generator passed under local Homebrew CPython 3.14.5. Comparing
all generated packages established the compression difference before the fix.

## Producer comparison

| Component | Local producer | Reproduced CI producer |
| --- | --- | --- |
| OS / architecture | Ubuntu 24.04.5 / x86-64 | Ubuntu 24.04.5 / x86-64 |
| CPython | 3.14.5, GCC 12.3.0, May 10 build | 3.14.5, Clang 22.1.3, June 2 build |
| Python compression | Homebrew zlib-ng 2.3.3, compatibility mode | Built-in zlib 1.3.1 |
| Reported zlib version | `1.3.1.zlib-ng` | `1.3.1` |
| SQLite | 3.53.2 | 3.53.1 |
| Pyogrio / GDAL | 0.13.0 / 3.12.4 | 0.13.0 / 3.12.4 |

The five GeoPackages, truncated malformed GeoPackage, and unsupported input
were identical. All four ZIP archives differed. Every member name, order,
uncompressed byte, CRC-32, date, permission, flag, extra field, and comment
matched. The differing payloads were raw deflate streams. Local/central header
compressed lengths and the subsequent member/central-directory offsets changed
as a consequence; metadata was not the cause.

For `baseline.zip`, the complete member comparison was:

| Member | Uncompressed bytes (identical) | Reviewed compressed bytes | CI compressed bytes | Payload identical? |
| --- | ---: | ---: | ---: | --- |
| lines.cpg | 5 | 7 | 7 | yes |
| lines.dbf | 228 | 40 | 40 | yes |
| lines.prj | 407 | 261 | 259 | no |
| lines.shp | 276 | 51 | 50 | no |
| lines.shx | 116 | 35 | 32 | no |
| points.cpg | 5 | 7 | 7 | yes |
| points.dbf | 390 | 52 | 51 | no |
| points.prj | 407 | 261 | 259 | no |
| points.shp | 212 | 53 | 53 | yes |
| points.shx | 132 | 44 | 42 | no |

For example, the entire `lines.shx` compressed stream was:

```text
reviewed: 636050e762c00eac5e30333030e3906460507140a5f102230606060d06068638100d00
CI:       636050e762c00eac5e30333030e3906460507140a5f1022320d600e238100d00
```

The variants had the same differing streams for their retained members;
`unsafe.zip` renamed `lines.shp` to `../lines.shp` without changing its content.

| Archive | Reviewed / CI length | Reviewed SHA-256 | Original CI producer SHA-256 |
| --- | --- | --- | --- |
| baseline.zip | 1783 / 1772 | `6a7030b23c64f7963c89999389398614479a05a5d72a02db856f92f92b2e03ee` | `70d9fac8e6240e79b22cd35d8ac40be3b68a1850db4aba02f39e128908f6581e` |
| missing_line_crs.zip | 1428 / 1419 | `0b1bd606470e74549c98b5ac8e43b6b0b2bf909702c46f9e6c3964e3ae927f32` | `50d958cc647fe6a2c0f0652d4dd5cbab92516a874de13bd619502d28692403b9` |
| incomplete.zip | 1654 / 1646 | `293919a580e4249bb96d81f742b9ba4817f88d46112c2bfb2c52f207aa821844` | `edf28c3919d6ea6ffd5d9b216187952fb1eb65d67499736006998fb3d92eb9f3` |
| unsafe.zip | 1789 / 1778 | `f8f2179a3d5ea437f85f9adeba81e0f6140f7cfbcb25e9f94fd7cfb8421c091b` | `03763b230595dc9b140157e16b62fdb823971666fe10e2e8392938af9409996c` |

## Cause and fix

The old generator delegated deflate to Python's ambient zlib. The engine
fingerprint covered neither that library nor its build configuration. Matching
Python and GIS versions therefore did not imply matching producer bytes.
Trying stock zlib levels 1 through 9 did not reproduce the differing streams.

The [Homebrew formula](https://github.com/Homebrew/homebrew-core/blob/main/Formula/z/zlib-ng-compat.rb)
disables zlib-ng's additional deflate strategies. A fresh zlib-ng 2.3.3 build
with the default strategies also differed. Rebuilding with
`--without-new-strategies` reproduced every reviewed member's compressed bytes.
The setup script pins the source archive by SHA-256
`f9c65aa9c852eb8255b636fd9f07ce1c406f061ec19a2e7d508b318ca0c907d1`,
builds a static compressor, and the generator explicitly sets level 6, memory
level 8, and a raw 15-bit window. It encodes the corpus's small classic ZIP
profile directly because Python's ZIP writer cannot accept precompressed data.
This is fixture tooling, not a general-purpose archive writer or a runtime
dependency of GeoLint.

Both local Homebrew Python and CI's uv-managed Python now use that same
compressor. Byte-exact production is declared for Linux x86-64, CPython 3.14.5,
the locked GIS stack, and the pinned compressor recipe. The existing SQLite
header and DBF date normalization remain necessary. Changes to Python, GDAL,
SQLite layout, compression source, or build options must pass the entire byte
comparison before being considered compatible. The setup requires Bash, curl,
sha256sum, tar, make, and a C compiler. No network access or compilation happens
during tests or generation; setup is explicit and CI runs it before the gate.

No reviewed input, input hash, expected result, or engine source was changed.

## Reproduction and regression evidence

To reproduce the original failure without touching current reviewed inputs,
use uv 0.12.21 and a separate managed-Python environment:

```sh
repro_dir="$(mktemp -d)"
git archive f4830b1253b79ac3e2458d9ae962fb51de1d5b67 tests/conformance/v1 \
  | tar -x -C "$repro_dir"
UV_PYTHON_INSTALL_DIR="$repro_dir/python" \
UV_PROJECT_ENVIRONMENT="$repro_dir/venv" \
  uv sync --locked --python 3.14.5 --managed-python
"$repro_dir/venv/bin/python" \
  "$repro_dir/tests/conformance/v1/generators/build_packages.py" --check
```

With the fix, run setup and the generator command from the corpus README.
The generator compares every generated package against its reviewed bytes,
including all four ZIP archives. The regression was observed failing before
the producer fix and passing after it in the reproduced CI environment. It
now runs on Linux x86-64 independently of the engine fingerprint, so a changed
fingerprint cannot conceal producer drift.

`test_package_generator.py` changes only compression in isolated copies of
each of the four ZIPs, preserving member contents. The real `--check` command
must reject each changed archive and leave all copied package bytes untouched.
`test_conformance_corpus.py` passed all 33 tests with both local and managed
Python, covering reviewed identities, the public core, the real CLI, canonical
JSON, logical Findings GeoPackages, and generator reproduction.
