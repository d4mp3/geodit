# Engineering Standards

These standards apply to the GeoLint CLI and the shared validation core.
Product requirements belong in the phase specifications; domain terminology
belongs in `CONTEXT.md`; architectural decisions belong in `docs/adr/`.

## Python

- Use Python 3.14 and the versions declared in `pyproject.toml`.
- Use Ruff for formatting and linting.
- Use strict Mypy configuration for typed modules.
- Every function and method must have complete type annotations.
- Avoid `Any` unless the boundary genuinely cannot be typed.
- Write concise, idiomatic Python and comment on why, not what.
- Use Conventional Commits: `type(scope): description`.

## Architecture

- Keep deterministic validation logic in the shared core package.
- Keep CLI code limited to command definitions, argument handling, filesystem
  or stream I/O, user-facing messages, and exit codes.
- Do not import Django, Celery, Redis, S3, or database infrastructure into
  the validation core.
- Keep adapters and infrastructure outside domain logic.
- Avoid global mutable state during validation.
- Prefer existing repository patterns over new abstractions.

## Click CLI

- Use Click directly for command definitions and option parsing.
- Keep Click command functions thin; delegate validation behavior to services
  or core functions.
- Use explicit option and argument types.
- Keep terminal messages separate from structured JSON output.
- Preserve the documented exit codes:
  - `0` for PASS,
  - `1` for validation FAIL,
  - `2` for Technical Failures other than an unsupported Dataset Artifact format,
  - `3` for Validation Contract access failures and Contract Validation Failures,
  - `4` for an unsupported Dataset Artifact format,
  - `5` for JSON or Findings GeoPackage artifact failures,
  - `64` for usage and Execution Profile configuration errors,
  - `130` for cooperative cancellation.
- Add a new exit code only when the caller must take a different action
  (for example, retry a temporarily unavailable source). Otherwise reuse the
  existing class and distinguish the cause by a stable diagnostic `code`.

## GIS and untrusted input

- Treat GeoPackage and ZIP/Shapefile input as untrusted.
- Ensure GDAL/OGR datasets and layers are closed, preferably with context
  managers or an equivalent explicit lifecycle.
- Check CRS presence and compatibility before spatial validation.
- Account for memory usage and C-library failure modes when using GDAL/OGR,
  GEOS, Shapely, or pyproj.
- Keep resource and input-size limits explicit and testable.

## Testing

- Add or update tests for every behavior change.
- New validation rules require passing and failing fixtures.
- Use fixed contracts and input fixtures for determinism tests.
- Test CLI commands with Click's supported test runner utilities.
- Verify exit codes, structured output, and separation of technical errors from
  business-rule failures.
- Use fixtures for dependency injection and setup.

## Results and errors

- Keep technical execution errors separate from business-rule failures.
- Use stable textual `rule_id` values in structured results.
- Do not use user-facing messages as a substitute for structured error data.
- Preserve the distinction between PASS, FAIL, and technical execution error.
- Include actionable `suggested_action` data where required by the contract.

## Build, containers, and CI

- Use `uv` for dependency resolution, environments, and builds.
- Keep package metadata and dependency versions in `pyproject.toml`.
- In Dockerfiles, use the pinned standalone `uv` binary rather than basing the
  entire image on the Astral `uv` image.
- Use GitHub Actions for tests, linting, type checking, and package builds.
- CI must run the same quality checks expected locally.

## Code review

Reviews check both the originating specification and these standards. A
change that needs to violate a standard should update this document or record
an ADR rather than silently bypassing the rule.
