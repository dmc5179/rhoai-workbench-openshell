# Claude Code instructions

@AGENTS.md

`AGENTS.md` holds the plan, status table, decision log and working rules for every agent (Claude, Codex,
opencode). Keep the plan there; don't duplicate it here.

Claude-specific:
- Track multi-step work with claude-mem `work_state_write` (list `next-repos-2026-12-18`) as well as the
  status table in `AGENTS.md`.
- Delegate to Codex by default (`/codex-delegate`); security reviews go to `/opencode-delegate`.
- The KUBECONFIG for the shared cluster lives outside this repo; set it inline on every call and never copy
  it here.
