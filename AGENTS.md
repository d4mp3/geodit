## Agent skills

### Issue tracker

Issues and PRDs for this repo live in GitHub Issues; use the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Use the default triage labels: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, and `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

This is a single-context repo: read root `CONTEXT.md` and relevant ADRs under `docs/adr/`. See `docs/agents/domain.md`.

### User documentation

The published user docs live in `user-docs/`; everything under `docs/` is internal and never published. Changes to CLI flags, Rule Types, exit codes or result/error schemas update `user-docs/` in the same PR. When touching the docs, check them with `uv run --only-group docs mkdocs build --strict`; the docs build is not part of the Git hooks.

### Code comments

Comment strictly on *why*, not *what*. Explain non-obvious invariants, workarounds, format/binary quirks, or boundary guarantees. Never narrate standard control flow or restate types. If the code is clear on its own, leave it uncommented.

### Quality checks

Use the configured Git hooks as the quality gate. The pre-commit hook runs Ruff and Mypy on every commit; it does not run tests. The pre-push hook runs Pytest, skipping tests marked `slow` or `ci_only`, which CI runs. Treat a successful hook run as verification and do not repeat the same checks separately before or after the commit or push.

Keep the implementation feedback loop targeted: run a specific test, test file, or focused tool check whenever it helps implement or diagnose a change faster. Run standalone full-suite checks only when diagnosing a relevant failure, when the task will not be pushed, or when the hooks are unavailable.

### Commit messages

Write Conventional Commits as one subject line: `type(scope): imperative lowercase summary (#issue)`.

- Types: `feat`, `fix`, `refactor`, `test`, `docs`, `build`, `ci`, `chore`. Scopes follow the area touched: `core`, `cli`, `conformance`, `stress`.
- The subject line is the whole message; details belong in the issue or pull request. A body earns its place only for a non-obvious why, kept to one or two lines.
- Leave out `Co-Authored-By` and any other attribution trailer.
- Examples from history: `feat(core): generate findings GeoPackage (#37)`, `refactor(cli): isolate validation invocation (#45)`, `ci(stress): add scheduled ceiling and calibration evidence (#42)`.
