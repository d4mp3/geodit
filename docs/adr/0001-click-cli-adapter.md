# ADR 0001: Use Click directly for Local Validation CLI parsing

Status: accepted

The [Phase 01 CLI decision](https://github.com/d4mp3/geolint/issues/6) chose
Typer as the argument parser. [Issue #45](https://github.com/d4mp3/geolint/issues/45)
supersedes that parser choice with a directly defined Click group. The supported
entry point is the `geolint` executable with `validate` and `v`, not the Python
identity of a prior Typer object.

The other command, output, and exit decisions in #6 remain in force. This
migration preserved the Local Validation behavior available at that point. At
that point, unsupported package content exited 2; exit 4 and
the remaining output and presentation work belonged to
[#39](https://github.com/d4mp3/geolint/issues/39) and
[#40](https://github.com/d4mp3/geolint/issues/40).

Those tickets are now implemented: an unsupported Dataset Artifact format exits 4, as
specified in the current README and conformance adapter matrix. This historical
parser decision does not override the completed Phase 01 exit contract.

Click parses paths without opening them or checking existence, so Execution
Profile validation and output preflight retain their existing precedence over
input reads. The CLI uses Click's test runner. The Typer-generated completion
installation and display options are removed without a supported shell
completion contract.
