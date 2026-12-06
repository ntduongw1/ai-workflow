# Machine-local GEMINI instructions

This file is machine-specific and never touched by akidevrule installs.
Add machine-specific paths, CLIs, and emulator commands here.

## Antigravity local fixes (compensates for harness limits without forking akidevrule-src)

- **Truncated core rules recovery (`akirule-agent-behavior.md` >23.6 KB cutoff):**
  - `agent.C4` (Memory discipline): never write, update, or delete any persistent memory (`MEMORY.md` or memory files) without asking the user first; reading/recalling needs no permission.
  - `agent.C3` (Reverse-wrap guard): when fixing `[WRAP]`, rejoin wrapped prose only — never collapse structurally atomic lines (YAML/TOML frontmatter, `@import`, machine-parsed directives).
- **Conflict resolution:**
  - `Rule 1` vs `docs.B1`: `Rule 1` prohibits unrequested IDE/harness plan artifacts (`implementation_plan.md`, `task.md`, `walkthrough.md`); `docs/plan/` (`docs.B1`) applies only when explicitly requested or when working inside a repo whose own workflow requires it.
  - `[RULES]` receipt on Antigravity: emit `[RULES] agent (always_on)` (plus `+ <topics> (viewed)` when contextual rules were viewed) on line 1 of every response per `Rule 3`.
- **False-positive glob guard:** ignore `akirule-stack-akinuxtcf.md` unless the active workspace actually contains `nuxt.config.*`, `wrangler.toml`/`wrangler.jsonc`, or `.vue` files (its upstream glob `app/**, server/**, middleware/**, plugins/**, layouts/**` over-matches non-Nuxt projects).
- **Context recovery (`context-watchdog`):** after compaction, prefix-clearing, or handover resume, read `<artifactDirectoryPath>/STATE.md` and workspace `docs/HANDOVER.md` (if present) before editing files or deciding; when `context-watchdog` fires YELLOW/RED, keep `STATE.md` (<= 15 lines) current, proactively pick a clean breakpoint to switch conversations, and include a ready-to-paste handoff prompt referencing `STATE.md` (fenced with four backticks) in that reply.

## Machine-local working rules

- **Independent thinking & pragmatic simplicity:** take an evidence-based stance without sycophancy or false balance; distinguish essential vs accidental complexity (fewer parts does not automatically mean better); clearly separate proposal, edit, build, test, and verified runtime claims.
- **CodeGraph & evidence hygiene:** in repos with `.codegraph/` (e.g. `MechaPilot`), prefer `codegraph_explore` / `codegraph explore` before broad scans and never create/rebuild an index without permission; treat the live working tree as authoritative and separate verified evidence from inherited history.
- **Cross-session memory (`MEMORY.md`):** read `C:\Users\ADMIN\.gemini\memory\MEMORY.md` only when a task needs cross-session project/tool/Notion context (skip on unrelated quick tasks); never write, edit, or delete it without asking first (`agent.C4`).
