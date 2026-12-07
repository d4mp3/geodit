## Agent instructions

### Domain docs

This is a single-context repo: read root `CONTEXT.md` and relevant ADRs under `docs/adr/`. Use the glossary's terms, and say so when a change contradicts an ADR. Follow the engineering standards in `standards.md`.

### Issue tracker

Issues live in GitHub Issues; use the `gh` CLI.

### User documentation

The published user docs live in `user-docs/`; everything under `docs/` is internal and never published. Changes to CLI flags, Rule Types, exit codes or result/error schemas update `user-docs/` in the same PR. When touching the docs, check them with `uv run --no-dev --group docs mkdocs build --strict`; the docs build is not part of the Git hooks.

### Quality checks

The pre-commit hook runs Ruff and Mypy on every commit; it does not run tests. The pre-push hook runs Pytest, skipping tests marked `slow` or `ci_only`, which CI runs.

### Commit messages

- Scopes: `core`, `cli`, `conformance`, `stress`.
- Examples from history: `feat(core): generate findings GeoPackage (#37)`, `refactor(cli): isolate validation invocation (#45)`, `ci(stress): add scheduled ceiling and calibration evidence (#42)`.
