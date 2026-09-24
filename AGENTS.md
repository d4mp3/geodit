## Agent skills

### Issue tracker

Issues and PRDs for this repo live in GitHub Issues; use the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Use the default triage labels: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, and `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

This is a single-context repo: read root `CONTEXT.md` and relevant ADRs under `docs/adr/`. See `docs/agents/domain.md`.

### Code comments

Comment strictly on *why*, not *what*. Explain non-obvious invariants, workarounds, format/binary quirks, or boundary guarantees. Never narrate standard control flow or restate types. If the code is clear on its own, leave it uncommented.
